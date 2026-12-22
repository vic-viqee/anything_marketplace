# Anything Marketplace

A P2P marketplace MVP built with FastAPI and Next.js.

## Features

- Browse products (no login required)
- Seller product management
- Real-time chat between buyers and sellers
- M-Pesa STK payments via FluxPay (product purchase + subscription upgrade)
- Admin dashboard with analytics

## Tech Stack

- **Backend**: FastAPI, PostgreSQL, Redis, WebSockets
- **Frontend**: Next.js 16, Tailwind CSS
- **Real-time**: Redis pub/sub + WebSockets

## Quick Start (Docker, recommended for local)

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env.local
# Fill FLUXPAY_* in .env (UI-first: FluxPay dashboard -> create dedicated business -> API key)

# Backend + Postgres + Redis
docker compose up --build

# Optional: include frontend container too
docker compose --profile full up --build
```

- API: http://localhost:8000 (health: `/health`)
- Frontend (local `npm run dev` or `--profile full`): http://localhost:3000

## Quick Start (manual)

### Prerequisites

- Python 3.11+
- Node.js 18+
- PostgreSQL
- Redis (optional)

### Backend

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your settings (including FLUXPAY_* for this project's own FluxPay business)
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Visit http://localhost:3000

## FluxPay (M-Pesa) local test flow

This project must use its **own FluxPay business/merchant credentials** (no shared secrets).

1. **Phase 0 (UI first):** FluxPay dashboard -> sign up dedicated Anything Marketplace business -> create API key -> validate key -> save `FLUXPAY_API_KEY/SECRET` in `.env`.
2. **Run backend** locally (`docker compose up --build` or uvicorn) and expose webhook with ngrok:
   ```bash
   ngrok http 8000
   ```
3. **Register webhook (dashboard UI first):** URL = `https://<ngrok>/api/v1/webhooks/fluxpay`, events `payment.success`, `payment.failed`.
   - Automation alternative: `python scripts/register_fluxpay_webhook.py --url https://<ngrok>/api/v1/webhooks/fluxpay`
4. Copy webhook secret to `FLUXPAY_WEBHOOK_SECRET`, restart backend, then **send dashboard Test Ping** (expect 2xx). `ping` is acknowledged.
5. **Sandbox STK test:** use phone `254708374149`. Verify product checkout + subscription upgrade flows, success/failed handling, replay/idempotency, and polling fallback (`/api/v1/payments/check/{checkoutRequestId}` / `/api/v1/auth/payment-status/{checkoutRequestId}`).
6. **After ngrok restart:** re-register/update webhook URL and send Test Ping before another STK.

Deployed webhook URL: `https://anything-marketplace-api.onrender.com/api/v1/webhooks/fluxpay`

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| DATABASE_URL | PostgreSQL connection string | postgresql://postgres:postgres@localhost:5432/marketplace |
| REDIS_HOST | Redis host | localhost |
| REDIS_PORT | Redis port | 6379 |
| SECRET_KEY | JWT secret key | (change in production) |
| ACCESS_TOKEN_EXPIRE_MINUTES | Token expiry | 60 |
| FLUXPAY_API_URL | FluxPay base URL | https://fluxpay-backend.onrender.com |
| FLUXPAY_API_KEY | FluxPay API key (server-side only) |  |
| FLUXPAY_API_SECRET | FluxPay API secret (server-side only) |  |
| FLUXPAY_WEBHOOK_SECRET | FluxPay webhook signing secret |  |

## API Endpoints

### Auth
- `POST /api/v1/auth/register` - Register new user with role and subscription tier
- `POST /api/v1/auth/login` - Login (phone OR username)
- `GET /api/v1/auth/me` - Get current user
- `PATCH /api/v1/auth/me` - Update username or password
- `POST /api/v1/auth/me/profile-image` - Upload profile photo
- `POST /api/v1/auth/me/kyc` - Submit KYC verification (ID + selfie)

### Products
- `GET /api/v1/products/feed` - Latest approved listings (paginated, cached, featured first)
- `GET /api/v1/products` - All listings (with search)
- `GET /api/v1/products/{id}` - Single product
- `POST /api/v1/products` - Create listing (seller required)
- `PUT /api/v1/products/{id}` - Update listing
- `DELETE /api/v1/products/{id}` - Delete listing
- `POST /api/v1/products/{id}/mark-sold` - Mark as sold
- `POST /api/v1/products/{id}/feature` - Feature a listing (uses tier quota)
- `DELETE /api/v1/products/{id}/feature` - Remove featured status
- `GET /api/v1/products/categories` - List categories
- `POST /api/v1/products/categories` - Create category
- `POST /api/v1/products/{id}/ratings` - Rate seller
- `GET /api/v1/products/users/{id}/ratings` - Get user rating stats
- `GET /api/v1/products/my-products` - Seller's products

### Reports
- `POST /api/v1/reports` - Report a product or user

### Admin
- `GET /api/v1/admin/analytics` - Dashboard stats
- `GET /api/v1/admin/products/pending` - Pending products
- `POST /api/v1/admin/products/{id}/approve` - Approve product
- `POST /api/v1/admin/products/{id}/reject` - Reject product
- `POST /api/v1/admin/products/bulk` - Bulk approve/reject
- `GET /api/v1/admin/users` - List users (searchable)
- `GET /api/v1/admin/users/{id}` - Get user details
- `PATCH /api/v1/admin/users/{id}/role` - Update user role
- `PATCH /api/v1/admin/users/{id}/deactivate` - Toggle user status
- `PATCH /api/v1/admin/users/{id}/suspend` - Suspend/unsuspend user
- `PATCH /api/v1/admin/users/{id}/subscription` - Update subscription tier
- `DELETE /api/v1/admin/users/{id}` - Delete user
- `DELETE /api/v1/admin/products/{id}` - Delete product
- `GET /api/v1/admin/kyc/pending` - Get pending KYC submissions
- `POST /api/v1/admin/kyc/{id}/approve` - Approve KYC
- `POST /api/v1/admin/kyc/{id}/reject` - Reject KYC
- `GET /api/v1/admin/reports` - List reports
- `PATCH /api/v1/admin/reports/{id}` - Update report status
- `GET /api/v1/admin/export/users.csv` - Export users CSV
- `GET /api/v1/admin/export/products.csv` - Export products CSV
- `POST /api/v1/admin/notify` - Send notification to user

### Chat
- `POST /api/v1/chat/conversations` - Create conversation
- `GET /api/v1/chat/conversations` - List user's conversations
- `GET /api/v1/chat/conversations/{id}` - Get messages
- `POST /api/v1/chat/messages` - Send message
- `POST /api/v1/chat/conversations/{id}/read` - Mark read
- `GET /api/v1/chat/nudges` - Get conversation nudges
- `GET /api/v1/chat/unread-count` - Get unread message count

### WebSocket
- `WS /api/v1/ws/chat?token={jwt}` - Real-time chat connection

### Admin
- `GET /api/v1/admin/analytics` - Dashboard stats
- `GET /api/v1/admin/products/pending` - Pending products
- `POST /api/v1/admin/products/{id}/approve` - Approve product
- `POST /api/v1/admin/products/{id}/reject` - Reject product
- `POST /api/v1/admin/products/bulk` - Bulk approve/reject
- `GET /api/v1/admin/users` - List users (searchable)
- `GET /api/v1/admin/users/{id}` - Get user details
- `PATCH /api/v1/admin/users/{id}/role` - Update user role
- `PATCH /api/v1/admin/users/{id}/deactivate` - Toggle user status
- `DELETE /api/v1/admin/users/{id}` - Delete user
- `DELETE /api/v1/admin/products/{id}` - Delete product
- `GET /api/v1/admin/export/users.csv` - Export users CSV
- `GET /api/v1/admin/export/products.csv` - Export products CSV
- `POST /api/v1/admin/notify` - Send notification to user

## Frontend Pages

| Route | Description |
|-------|-------------|
| `/` | Product feed with category filters |
| `/login` | Login (phone or username) |
| `/register` | Registration with role selection |
| `/post` | Post new listing (sellers only) |
| `/profile` | Settings: Profile & Account tabs |
| `/messages` | Chat conversations |
| `/admin` | Admin dashboard (admins only) |

## Features

### Subscription Tiers

| Tier | Featured Listings | Verified Badge | Price |
|------|-------------------|----------------|-------|
| Free | 0 | No | Free |
| Basic | 1 | No | Contact admin |
| Standard | 3 | Yes | Contact admin |
| Premium | 5 | Yes | Contact admin |

- Featured listings appear at the top of the product feed
- Featured status lasts for 7 days by default
- Standard and Premium tiers include verified seller badge
- Existing sellers are grandfathered (no KYC required for them)

### Image Handling
- Images are automatically compressed on upload (max 1200px width for products, 400px for profiles)
- Converted to JPEG for consistent format and smaller file sizes
- Local development: stored in `/uploads` directory
- Production: uploaded to Cloudinary CDN (set STORAGE_TYPE=cloudinary)

### Authentication
- JWT-based authentication with 60-minute token expiry
- Login accepts either phone number or username
- Secure password hashing with bcrypt
- Token invalidation on password change (password_version increments, invalidates old tokens)

### Caching
- Product feed is cached in Redis (5-minute TTL)
- Reduces database load for frequently accessed endpoints

### Security
- Token invalidation on password change
- File size validation (10MB max)
- CORS restricted to configured origins
- Current password required to change password

### Theming
- Light/dark mode toggle in navbar
- Persists preference to localStorage
- Respects system preference on first visit

## Testing

```bash
# Run all backend tests
python -m pytest tests/ -v

# Run specific test file
python -m pytest tests/test_auth.py -v

# Run with coverage
python -m pytest --cov=app --cov-report=term-missing
```

## Admin Features

1. **Analytics Dashboard**: View total users, products, pending approvals, and sold items
2. **Product Moderation**: Approve or reject seller listings before they appear publicly
3. **User Management**: Change roles (customer/seller/admin), suspend users, or delete accounts
4. **KYC Review**: Review and approve/reject seller identity verification submissions
5. **Subscription Management**: View and update seller subscription tiers
6. **Reports Management**: Review and resolve user reports about suspicious products or users

---

## How It Works

Anything Marketplace uses a **"Pay on Delivery"** model - buyers and sellers connect directly, and payment happens when the buyer receives the item.

### For Buyers

1. **Browse** - Visit the home page to see approved products
2. **Search** - Filter by category or browse all listings  
3. **View Details** - Click any product to see full details, price, and seller info
4. **Contact Seller** - Use inbuilt chat OR WhatsApp to message the seller
5. **Pay on Delivery** - Meet the seller, inspect the item, and pay when you receive it

### For Sellers

1. **Register** - Create account, choose "Seller" role, select subscription tier
2. **Submit KYC** - Upload ID card front and selfie for identity verification
3. **Post Ad** - Fill in title, description, price, and upload an image
4. **Wait for Approval** - Your product won't appear in the feed until an admin approves it
5. **Check Status** - Visit "My Products" to see pending/approved status
6. **Feature Listings** - Use your tier's featured quota to pin listings to top
7. **Get Notified** - Receive in-app notification when your product is approved
8. **Close Sale** - When buyer pays, mark the item as "Sold"

### For Admins

1. **Review Products** - Go to `/admin` dashboard to see pending products
2. **Approve or Reject** - Click to approve (goes live) or reject (seller is notified)
3. **Manage Users** - View all users, change roles, suspend accounts, or delete
4. **Review KYC** - Approve or reject seller identity verification submissions
5. **Manage Subscriptions** - View and update seller subscription tiers
6. **Handle Reports** - Review and resolve reports about suspicious products/users
7. **View Analytics** - See total users, products, pending approvals, and sold items

### Key Workflows

**Product Approval Flow:**
```
Seller posts product → Product status: "Pending Approval" → Admin approves → Product goes live → Seller notified
```

**Buyer-Seller Communication:**
```
Buyer views product → Clicks "Message Seller" OR "WhatsApp" → Inbuilt chat OR WhatsApp opens → Agree on meeting → Pay on delivery
```

**Selling an Item:**
```
Seller receives buyer → Shows item → Buyer pays → Seller marks item as "Sold" → Item removed from feed
```