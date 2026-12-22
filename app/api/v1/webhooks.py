from fastapi import APIRouter, Depends, HTTPException, status, Request, Header
from sqlalchemy.orm import Session
from pydantic import BaseModel
from app.core.database import get_db
from app.core.config import get_settings
from app.services.payment_reconcile import reconcile_fluxpay_event
import hmac
import hashlib
import json

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
settings = get_settings()


class FluxPayWebhookPayload(BaseModel):
    event: str
    timestamp: str
    data: dict


def verify_webhook_signature(payload: bytes, signature: str | None, secret: str) -> bool:
    """Verify webhook signature from FluxPay (HMAC-SHA256 over raw bytes)."""
    if not signature or not secret:
        return False
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


async def _handle_fluxpay_webhook(request: Request, x_webhook_signature: str | None, db: Session):
    raw_body = await request.body()
    try:
        payload_json = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON")

    # Fail closed: webhook secret must be configured for real processing.
    secret = (settings.FLUXPAY_WEBHOOK_SECRET or "").strip()
    if not secret:
        # Never process unsigned webhooks in production.
        if not settings.DEBUG:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Webhook secret not configured")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Webhook secret not configured")

    if not verify_webhook_signature(raw_body, x_webhook_signature, secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature")

    event = str(payload_json.get("event") or "")
    data = payload_json.get("data") or {}
    if not isinstance(data, dict):
        data = {}

    # Ack test/unknown events with 2xx (FluxPay test ping uses "ping").
    if event not in {"payment.success", "payment.failed"}:
        return {"received": True, "ignored": True, "event": event}

    checkout_request_id = data.get("checkoutRequestId") or data.get("checkout_request_id")
    reference = data.get("reference") or data.get("accountReference") or data.get("account_reference")
    amount = data.get("amount") if data.get("amount") is not None else data.get("amountKes")
    receipt = data.get("mpesaReceiptNo") or data.get("mpesa_receipt_no")
    failure_reason = data.get("failureReason") or data.get("resultDesc") or data.get("result_desc")

    if not checkout_request_id:
        return {"received": True, "ignored": True, "reason": "missing_checkout_request_id"}

    status_value = "SUCCESS" if event == "payment.success" else "FAILED"
    result = reconcile_fluxpay_event(
        db,
        checkout_request_id=str(checkout_request_id),
        status=status_value,
        reference=str(reference) if reference else None,
        amount=amount,
        mpesa_receipt_no=str(receipt) if receipt else None,
        failure_reason=str(failure_reason) if failure_reason else None,
    )

    if not result.ok:
        # Amount mismatch / invalid payload: 400 so it's visible; idempotent otherwise.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.message)

    return {
        "received": True,
        "event": event,
        "status": result.status,
        "kind": result.kind,
        "payment_id": result.payment_id,
        "order_id": result.order_id,
        "user_id": result.user_id,
    }


@router.post("/fluxpay")
async def fluxpay_webhook(
    request: Request,
    x_webhook_signature: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """Handle webhook from FluxPay payment service"""
    return await _handle_fluxpay_webhook(request, x_webhook_signature, db)


@router.get("/fluxpay")
async def test_webhook(db: Session = Depends(get_db)):
    """Test endpoint to verify webhook is working"""
    return {"message": "FluxPay webhook endpoint is active"}
