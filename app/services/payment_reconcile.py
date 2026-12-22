from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.models import (
    Order,
    OrderStatus,
    Payment,
    PaymentStatus,
    Product,
    ProductStatus,
    User,
    UserRole,
)
from sqlalchemy.sql import func


@dataclass
class ReconcileResult:
    ok: bool
    status: str
    kind: str = "unknown"  # product|subscription|unknown
    message: str = ""
    payment_id: int | None = None
    order_id: int | None = None
    user_id: int | None = None


def _norm_status(value: str | None) -> str:
    return str(value or "").upper()


def _is_success(status: str) -> bool:
    return _norm_status(status) in {"SUCCESS", "COMPLETED", "PAID"}


def _is_failed(status: str) -> bool:
    return _norm_status(status) in {"FAILED", "CANCELLED", "CANCELED"}


def reconcile_fluxpay_event(
    db: Session,
    *,
    checkout_request_id: str,
    status: str,
    reference: str | None = None,
    amount: Any = None,
    mpesa_receipt_no: str | None = None,
    failure_reason: str | None = None,
) -> ReconcileResult:
    """Idempotent reconciliation for both product and subscription FluxPay payments.

    Rules:
    - Prefer checkout_request_id lookup; keep reference for debugging/fallback.
    - Never downgrade a recorded SUCCESS to FAILED.
    - On SUCCESS: also create/confirm order + mark product SOLD (product flow)
      or activate tier (subscription flow).
    """
    checkout_request_id = str(checkout_request_id)
    normalized = _norm_status(status)

    payment = (
        db.query(Payment)
        .filter(Payment.fluxpay_checkout_request_id == checkout_request_id)
        .first()
    )
    if not payment and reference:
        payment = db.query(Payment).filter(Payment.reference == reference).first()

    if payment:
        return _reconcile_product_payment(
            db,
            payment=payment,
            checkout_request_id=checkout_request_id,
            normalized=normalized,
            reference=reference,
            amount=amount,
            mpesa_receipt_no=mpesa_receipt_no,
            failure_reason=failure_reason,
        )

    # Subscription flow stores pending checkout on User.
    user = (
        db.query(User)
        .filter(User.pending_payment_checkout_id == checkout_request_id)
        .first()
    )
    if user:
        return _reconcile_subscription_payment(
            db,
            user=user,
            checkout_request_id=checkout_request_id,
            normalized=normalized,
            reference=reference,
            amount=amount,
            failure_reason=failure_reason,
        )

    return ReconcileResult(
        ok=True,
        status="ignored",
        kind="unknown",
        message="No matching payment record",
    )


def _reconcile_product_payment(
    db: Session,
    *,
    payment: Payment,
    checkout_request_id: str,
    normalized: str,
    reference: str | None,
    amount: Any,
    mpesa_receipt_no: str | None,
    failure_reason: str | None,
) -> ReconcileResult:
    # Amount guard when known.
    if amount is not None and payment.amount is not None:
        try:
            if int(float(amount)) != int(payment.amount):
                return ReconcileResult(
                    ok=False,
                    status="amount_mismatch",
                    kind="product",
                    message="Payment amount mismatch",
                    payment_id=payment.id,
                )
        except (TypeError, ValueError):
            return ReconcileResult(
                ok=False,
                status="invalid_amount",
                kind="product",
                message="Invalid payment amount",
                payment_id=payment.id,
            )

    # Never downgrade success.
    if payment.status == PaymentStatus.SUCCESS:
        # Ensure side effects exist (idempotent repair).
        order = _ensure_order_for_payment(db, payment)
        _mark_product_sold_for_payment(db, payment)
        if reference and not payment.reference:
            payment.reference = reference
        db.commit()
        return ReconcileResult(
            ok=True,
            status="success",
            kind="product",
            message="Already processed",
            payment_id=payment.id,
            order_id=order.id if order else None,
        )

    if _is_success(normalized):
        payment.status = PaymentStatus.SUCCESS
        if mpesa_receipt_no:
            payment.mpesa_receipt_no = str(mpesa_receipt_no)
        if reference and not payment.reference:
            payment.reference = reference
        if not payment.fluxpay_checkout_request_id:
            payment.fluxpay_checkout_request_id = checkout_request_id
        db.commit()
        db.refresh(payment)

        order = _ensure_order_for_payment(db, payment)
        _mark_product_sold_for_payment(db, payment)
        db.commit()
        return ReconcileResult(
            ok=True,
            status="success",
            kind="product",
            message="Payment confirmed",
            payment_id=payment.id,
            order_id=order.id if order else None,
        )

    if _is_failed(normalized):
        # Do not overwrite success (handled above). Ignore if already failed.
        if payment.status != PaymentStatus.SUCCESS:
            payment.status = PaymentStatus.FAILED
            if reference and not payment.reference:
                payment.reference = reference
            if not payment.fluxpay_checkout_request_id:
                payment.fluxpay_checkout_request_id = checkout_request_id
            db.commit()
        return ReconcileResult(
            ok=True,
            status="failed",
            kind="product",
            message=failure_reason or "Payment failed",
            payment_id=payment.id,
        )

    # Pending/unknown intermediate status.
    if reference and not payment.reference:
        payment.reference = reference
        db.commit()
    return ReconcileResult(
        ok=True,
        status="pending",
        kind="product",
        message="Payment pending",
        payment_id=payment.id,
    )


def _ensure_order_for_payment(db: Session, payment: Payment) -> Order | None:
    existing = db.query(Order).filter(Order.payment_id == payment.id).first()
    if existing:
        # Ensure paid status if payment is success.
        if payment.status == PaymentStatus.SUCCESS and existing.status != OrderStatus.PAID:
            existing.status = OrderStatus.PAID
            db.add(existing)
        return existing

    product = db.query(Product).filter(Product.id == payment.product_id).first() if payment.product_id else None
    if not product:
        return None

    order = Order(
        buyer_id=payment.user_id,
        seller_id=product.seller_id,
        product_id=product.id,
        amount=payment.amount,
        status=OrderStatus.PAID if payment.status == PaymentStatus.SUCCESS else OrderStatus.PENDING,
        payment_id=payment.id,
    )
    db.add(order)
    db.flush()
    return order


def _mark_product_sold_for_payment(db: Session, payment: Payment) -> None:
    if not payment.product_id:
        return
    product = db.query(Product).filter(Product.id == payment.product_id).first()
    if not product:
        return
    if product.status == ProductStatus.AVAILABLE:
        product.status = ProductStatus.SOLD
        # Keep existing sold_at if set; otherwise set now.
        if not product.sold_at:
            product.sold_at = func.now()
        db.add(product)


def _reconcile_subscription_payment(
    db: Session,
    *,
    user: User,
    checkout_request_id: str,
    normalized: str,
    reference: str | None,
    amount: Any,
    failure_reason: str | None,
) -> ReconcileResult:
    # If already cleared (processed), treat as success/no-op.
    if not user.pending_payment_checkout_id:
        return ReconcileResult(
            ok=True,
            status="success",
            kind="subscription",
            message="Already processed",
            user_id=user.id,
        )

    if user.pending_payment_checkout_id != checkout_request_id:
        return ReconcileResult(ok=True, status="ignored", kind="subscription", message="Checkout mismatch", user_id=user.id)

    if _is_success(normalized):
        tier = user.pending_tier or user.subscription_tier or "free"
        user.role = UserRole.SELLER
        user.subscription_tier = tier
        user.subscription_started_at = func.now()
        user.pending_tier = None
        user.pending_payment_checkout_id = None
        user.payment_pending_at = None
        db.add(user)
        db.commit()
        return ReconcileResult(
            ok=True,
            status="success",
            kind="subscription",
            message="Subscription activated",
            user_id=user.id,
        )

    if _is_failed(normalized):
        # Do not downgrade an already-activated (cleared) subscription; handled above.
        user.pending_tier = None
        user.pending_payment_checkout_id = None
        user.payment_pending_at = None
        db.add(user)
        db.commit()
        return ReconcileResult(
            ok=True,
            status="failed",
            kind="subscription",
            message=failure_reason or "Payment failed",
            user_id=user.id,
        )

    return ReconcileResult(
        ok=True,
        status="pending",
        kind="subscription",
        message="Payment pending",
        user_id=user.id,
    )
