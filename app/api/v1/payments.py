from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from sqlalchemy.sql import func
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.models import User, Payment, PaymentStatus, Product, ProductStatus, Order, OrderStatus
from app.services.payment_service import fluxpay_client, FluxPayError
from app.services.payment_reconcile import reconcile_fluxpay_event

router = APIRouter(prefix="/api/v1/payments", tags=["payments"])


class InitiatePaymentRequest(BaseModel):
    product_id: int
    phone_number: str


class PaymentResponse(BaseModel):
    id: int
    amount: int
    status: str
    fluxpay_checkout_request_id: str | None
    created_at: str


@router.post("/initiate")
async def initiate_payment(
    request: InitiatePaymentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Initiate M-Pesa payment for a product"""

    # Get product
    product = db.query(Product).filter(Product.id == request.product_id).first()
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )

    if product.status != ProductStatus.AVAILABLE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Product is not available",
        )

    if product.seller_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot buy your own product",
        )

    # Format phone number
    phone = request.phone_number.replace("+", "").replace(" ", "")
    if not phone.startswith("254"):
        phone = "254" + phone[-9:]

    try:
        # Create pending payment record (reference created before insert for stable idempotency)
        import uuid

        # Use a deterministic short token until we have payment.id; update after insert.
        pending_ref = f"MKT-ORD-{product.id}-{current_user.id}-{str(uuid.uuid4())[:8]}"
        payment = Payment(
            user_id=current_user.id,
            product_id=product.id,
            amount=product.price,
            status=PaymentStatus.PENDING,
            reference=pending_ref,
        )
        db.add(payment)
        db.commit()
        db.refresh(payment)

        reference = f"MKT-ORD-{payment.id}"
        idempotency_key = f"{reference}-init"

        # Initiate payment with FluxPay
        result = await fluxpay_client.initiate_payment(
            amount=product.price,
            phone_number=phone,
            reference=reference,
            idempotency_key=idempotency_key,
        )

        # Update payment with checkout request ID and canonical reference
        payment.fluxpay_checkout_request_id = result.get("checkout_request_id")
        payment.reference = reference
        db.commit()

        return {
            "success": True,
            "payment_id": payment.id,
            "checkout_request_id": result.get("checkout_request_id"),
            "amount": product.price,
            "message": "STK push sent to your phone. Enter PIN to confirm.",
        }

    except FluxPayError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Payment service error: {e.message}",
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.get("/{payment_id}")
async def get_payment(
    payment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get payment details and status"""

    payment = (
        db.query(Payment)
        .filter(
            Payment.id == payment_id,
            Payment.user_id == current_user.id,
        )
        .first()
    )

    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    if payment.status == PaymentStatus.PENDING and payment.fluxpay_checkout_request_id:
        try:
            fluxpay_status = await fluxpay_client.check_payment_status(
                payment.fluxpay_checkout_request_id
            )
            reconcile_fluxpay_event(
                db,
                checkout_request_id=payment.fluxpay_checkout_request_id,
                status=fluxpay_status.get("status", "PENDING"),
                reference=payment.reference,
                amount=fluxpay_status.get("amountKes") or fluxpay_status.get("amount"),
                mpesa_receipt_no=fluxpay_status.get("mpesaReceiptNo"),
                failure_reason=fluxpay_status.get("failureReason"),
            )
        except Exception:
            pass

    db.refresh(payment)
    return {
        "id": payment.id,
        "amount": payment.amount,
        "status": payment.status.value,
        "fluxpay_checkout_request_id": payment.fluxpay_checkout_request_id,
        "mpesa_receipt_no": payment.mpesa_receipt_no,
        "reference": payment.reference,
        "created_at": payment.created_at.isoformat() if payment.created_at else None,
    }


@router.post("/check/{checkout_request_id}")
async def check_payment_status(
    checkout_request_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Check payment status (polling fallback; shares reconcile with webhook)"""

    payment = (
        db.query(Payment)
        .filter(
            Payment.fluxpay_checkout_request_id == checkout_request_id,
            Payment.user_id == current_user.id,
        )
        .first()
    )

    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    if payment.status == PaymentStatus.PENDING:
        try:
            fluxpay_status = await fluxpay_client.check_payment_status(checkout_request_id)
            reconcile_fluxpay_event(
                db,
                checkout_request_id=checkout_request_id,
                status=fluxpay_status.get("status", "PENDING"),
                reference=payment.reference,
                amount=fluxpay_status.get("amountKes") or fluxpay_status.get("amount"),
                mpesa_receipt_no=fluxpay_status.get("mpesaReceiptNo"),
                failure_reason=fluxpay_status.get("failureReason"),
            )
            gateway_error = fluxpay_status.get("error")
        except Exception:
            gateway_error = "status_check_failed"

    db.refresh(payment)
    response = {
        "status": payment.status.value,
        "checkout_request_id": checkout_request_id,
        "payment_id": payment.id,
        "order_created": bool(db.query(Order).filter(Order.payment_id == payment.id).first()),
    }
    if payment.status == PaymentStatus.PENDING and 'gateway_error' in locals() and gateway_error:
        response["gateway_status"] = "unknown"
        response["message"] = "FluxPay status unavailable; webhook reconciliation may still complete payment."
    return response


class OrderResponse(BaseModel):
    id: int
    buyer_id: int
    seller_id: int
    product_id: int
    amount: int
    status: str
    payment_id: int | None
    created_at: str

@router.post("/order", response_model=OrderResponse)
async def create_order_from_payment(
    payment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create an order from a successful payment (idempotent).

    Prefer calling the shared reconcile path; direct endpoint kept for compatibility.
    """
    payment = (
        db.query(Payment)
        .filter(
            Payment.id == payment_id,
            Payment.user_id == current_user.id,
            Payment.status == PaymentStatus.SUCCESS,
        )
        .first()
    )

    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Successful payment not found",
        )

    result = reconcile_fluxpay_event(
        db,
        checkout_request_id=payment.fluxpay_checkout_request_id or "",
        status="SUCCESS",
        reference=payment.reference,
        amount=payment.amount,
    )
    if not result.ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.message)

    order = db.query(Order).filter(Order.payment_id == payment.id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Order creation failed")

    return order
