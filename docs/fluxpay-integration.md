# FluxPay integration (Anything Marketplace)

This project uses **its own FluxPay business/merchant** and its own credentials. Do not reuse credentials from Delivery, ticketing, or Lipa Pole Pole.

## Phase 0 — merchant + API key (UI first)

1. Open the FluxPay dashboard and sign up a dedicated business for Anything Marketplace.
2. In **API Keys**, create a key named `marketplace-sandbox` (and `marketplace-production` later if applicable).
3. Copy the API key (`fpk_...`) and secret immediately — the secret is shown once.
4. Store them in the marketplace backend environment (Render service env vars / local `.env`):
   - `FLUXPAY_API_URL=https://fluxpay-backend.onrender.com`
   - `FLUXPAY_API_KEY=...`
   - `FLUXPAY_API_SECRET=...`
   - `FLUXPAY_WEBHOOK_SECRET=...` (Phase 1)
5. Validate the key with `GET /api/v1/business` using `X-API-Key` and `X-API-Secret` (dashboard “Test key” if available; curl is fine for automation).

No STK tests until Phase 0 is done.

## Phase 1 — webhook (after receiver exists)

Local receiver exists at `POST http://localhost:8000/api/v1/webhooks/fluxpay` (legacy alias `POST http://localhost:8000/webhooks/fluxpay`).

1. Start local ngrok: `ngrok http 8000`.
2. In the FluxPay dashboard **Webhooks**, create/update a webhook named `marketplace`:
   - URL: `<ngrok-url>/api/v1/webhooks/fluxpay`
   - Events: `payment.success`, `payment.failed`
3. Copy the webhook secret (shown once) into `FLUXPAY_WEBHOOK_SECRET` and restart the backend.
4. Press **Test ping** in the dashboard. Receiver must return 2xx; `ping` and unknown events are acknowledged, not processed as payments.
5. Deployed URL: `https://anything-marketplace-api.onrender.com/api/v1/webhooks/fluxpay`.

**ngrok lifecycle:** every tunnel restart changes the URL. Re-register/update the webhook URL in the dashboard, then send a test ping before any STK test.

## Contract notes

- Verify HMAC-SHA256 over the **exact raw request bytes** with `X-Webhook-Signature` (constant-time compare). Missing secret in production returns `503`, never a silent skip.
- Query status with `GET /api/v1/payments/{checkoutRequestId}` (not `/api/v1/payments/{id}/status` and not the internal `/api/mpesa/status/...`).
- Both webhook and `/api/v1/payments/check/{checkout_request_id}` call the same idempotent `reconcile_fluxpay_event`. Product success creates/confirms the Order and marks the Product SOLD; subscription success activates the tier. `payment.failed` never downgrades a recorded success.
- Store both `checkoutRequestId` and `reference` (`MKT-ORD-*` product, `MKT-SUB-*` subscription).
- Reversals are out of scope.

## Manual sandbox STK

Use dashboard “Send test payment” if available, or:
`POST /api/v1/payments/initiate` (JWT, product purchase) / `POST /api/v1/auth/initiate-payment` (subscription) with phone `254708374149`. Then check `/api/v1/payments/check/{checkout_request_id}` (product) or `/api/v1/auth/payment-status/{checkout_request_id}` (subscription), and use dashboard webhook **Replay** to verify idempotency.
