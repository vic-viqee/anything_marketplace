import httpx
from app.core.config import get_settings

settings = get_settings()


class FluxPayError(Exception):
    def __init__(self, message: str, code: str = None):
        self.message = message
        self.code = code
        super().__init__(message)


class FluxPayClient:
    def __init__(self):
        self.api_url = settings.FLUXPAY_API_URL
        self.api_key = settings.FLUXPAY_API_KEY
        self.api_secret = settings.FLUXPAY_API_SECRET
        self.webhook_secret = settings.FLUXPAY_WEBHOOK_SECRET

    async def initiate_payment(
        self,
        amount: int,
        phone_number: str,
        reference: str = None,
        idempotency_key: str | None = None,
    ) -> dict:
        """Initiate M-Pesa STK Push payment"""
        if not self.api_key or not self.api_secret:
            raise FluxPayError("FluxPay API not configured")

        headers = {
            "X-API-Key": self.api_key,
            "X-API-Secret": self.api_secret,
        }
        if idempotency_key:
            headers["X-Idempotency-Key"] = idempotency_key

        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(
                    f"{self.api_url}/api/v1/payments",
                    json={
                        "amount": amount,
                        "phoneNumber": phone_number,
                        "reference": reference,
                    },
                    headers=headers,
                    timeout=httpx.Timeout(120.0, connect=10.0),
                )

                try:
                    payload = response.json()
                except ValueError:
                    payload = {}

                if response.status_code == 200:
                    return {
                        "success": True,
                        "checkout_request_id": (payload.get("data") or {}).get(
                            "checkoutRequestId"
                        ),
                        "amount": amount,
                        "reference": reference,
                    }
                else:
                    message = payload.get("message") or payload.get("detail") or response.text[:200] or "Payment initiation failed"
                    raise FluxPayError(message, code=str(response.status_code))

            except httpx.TimeoutException:
                raise FluxPayError("Payment request timed out", code="timeout")
            except httpx.RequestError as e:
                raise FluxPayError(f"Payment request failed: {str(e)}", code="request")

    async def check_payment_status(self, checkout_request_id: str) -> dict:
        """Check payment status"""
        if not self.api_key or not self.api_secret:
            raise FluxPayError("FluxPay API not configured")

        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(
                    f"{self.api_url}/api/v1/payments/{checkout_request_id}",
                    headers={
                        "X-API-Key": self.api_key,
                        "X-API-Secret": self.api_secret,
                    },
                    timeout=httpx.Timeout(30.0, connect=5.0),
                )

                if response.status_code == 200:
                    try:
                        data = response.json()
                    except ValueError:
                        return {
                            "status": "unknown",
                            "checkoutRequestId": checkout_request_id,
                            "error": "invalid_json",
                        }
                    result = data.get("data", {}) if isinstance(data, dict) else {}
                    if isinstance(result, dict):
                        return result
                    return {"status": "unknown", "checkoutRequestId": checkout_request_id}
                else:
                    return {
                        "status": "unknown",
                        "checkoutRequestId": checkout_request_id,
                        "error": f"http_{response.status_code}",
                    }

            except httpx.TimeoutException:
                return {
                    "status": "unknown",
                    "checkoutRequestId": checkout_request_id,
                    "error": "timeout",
                }
            except httpx.RequestError:
                return {
                    "status": "unknown",
                    "checkoutRequestId": checkout_request_id,
                    "error": "request_error",
                }

    async def get_business_info(self) -> dict:
        """Get business info from FluxPay"""
        if not self.api_key or not self.api_secret:
            raise FluxPayError("FluxPay API not configured")

        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(
                    f"{self.api_url}/api/v1/business",
                    headers={
                        "X-API-Key": self.api_key,
                        "X-API-Secret": self.api_secret,
                    },
                    timeout=httpx.Timeout(30.0, connect=5.0),
                )

                if response.status_code == 200:
                    return response.json().get("data", {})
                else:
                    return {}

            except httpx.RequestError:
                return {}


# Singleton instance
fluxpay_client = FluxPayClient()