# CashFlow

A personal finance app, built with Django, Django REST Framework and PostgreSQL.
The home page answers one question: **how much can I safely spend per day for the rest of this month?**

## Features
- Income, expenses, refunds and transfers, with notes and receipt attachments
- Accounts: cash, bank, eSewa, Khalti and other wallets, with opening balances and history
- Recurring bills with in-app reminders; a due date can only be paid once
- Savings goals with progress and the monthly amount needed
- Weekly and monthly budgets with alert levels and a safe daily spending figure
- Analytics with month comparisons and rule-based insights
- Custom categories, search, filters, repeat, quick add and CSV export
- REST API with JWT at `/api/docs/` (expenses, budgets and summary)

## Architecture
```
Browser  -> Django views (session cookie + CSRF) --\
                                                    >-- services.py --> PostgreSQL
API client -> DRF /api/v1 (JWT) -------------------/
```
The web pages use HttpOnly session cookies, so no token is exposed to JavaScript.
JWT is used for API clients such as a mobile app or a script. Both share the same query logic.

## Security
| Area | What is done |
|---|---|
| Data isolation | Every query is filtered by the signed-in user; other ids return 404 |
| JWT | 15-minute access tokens, rotating refresh tokens, blacklist on logout, revoked on password change |
| Rate limiting | API: 30/min anonymous, 120/min signed in, 5/min per account on login. Web: login 8 per 5 min per account, sign-up 5 per hour |
| Admin | 404 for everyone except the one superuser in `ADMIN_OWNER_USERNAME`; configurable URL |
| Production | DEBUG off by default, HTTPS redirect, secure cookies, HSTS, Content-Security-Policy |

## Database design
- Composite indexes `(user, date, id)` and `(user, category, date)` match the common queries
- `CHECK` constraints for positive amounts, one budget per user and category, unique email
- Totals are computed in SQL with conditional aggregation; a test checks that dashboard queries do not grow with the data

## Run locally
```bash
python -m venv venv
venv\Scripts\activate            # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env           # macOS/Linux: cp .env.example .env
# edit .env: set POSTGRES_PASSWORD and ADMIN_OWNER_USERNAME
python manage.py migrate
python manage.py createsuperuser # use the same username as ADMIN_OWNER_USERNAME
python manage.py runserver
```
**Opening the admin:** log in at `/login/` with that account, then use the Admin link.

## API
| Method | Path (under `/api/v1/`) | Purpose |
|---|---|---|
| POST | `auth/register/` | Create an account |
| POST | `auth/token/` | Get access and refresh tokens |
| POST | `auth/token/refresh/` | Rotate tokens |
| POST | `auth/logout/` | Blacklist a refresh token |
| GET, POST | `auth/me/`, `auth/password/` | Profile, change password |
| GET, POST, PATCH, DELETE | `expenses/`, `expenses/{id}/` | Expenses (`q`, `category`, `date_from`, `date_to`, `sort`, `page`) |
| GET | `expenses/export/` | CSV download |
| GET, POST, PATCH, DELETE | `budgets/`, `budgets/{id}/` | Budgets |
| GET | `summary/` | Totals, categories, budget status |

## Tests
```bash
python manage.py test   # needs DJANGO_DEBUG=True (set in .env)
```

## Deploy
- **Docker:** set `DJANGO_SECRET_KEY` and `POSTGRES_PASSWORD` in `.env`, then `docker compose up --build`.
- **Render:** push to GitHub and create a Blueprint from `render.yaml`. To create your admin account,
  run `createsuperuser` from your machine with `DATABASE_URL` set to the database's external URL.
- After deploying, confirm `NUM_PROXIES` matches your host, or all visitors may share one rate limit.

## Upgrading an existing installation
Back up the database first (`pg_dump "$DATABASE_URL" -Fc -f before-cashflow.dump`), then deploy.
The Docker image runs `migrate` on start. Migrations `0004` and `0005` keep existing expenses
(same table and ids) as type "expense" and existing budgets as monthly budgets.
Old records have no account until you edit them, so they are not part of any account balance.

## Known limits and next steps
Email verification, password reset and emailed bill reminders need an email provider.
The accounts, bills and goals screens have no API endpoints yet.
Receipts are stored in the database (2 MB each), so they count toward its storage limit.
