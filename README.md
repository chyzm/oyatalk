# OyaTalk

A multi-tenant WhatsApp-first healthcare platform. Patients order medication and consult doctors entirely through WhatsApp. Pharmacies and doctors manage their work through a web dashboard. A super admin panel provides full oversight with real number access, KYC review, and audit logging.

---

## What has been built

### Architecture

- **WhatsApp as the patient interface** — patients never need to visit the web app. All ordering, consultation, location sharing, and status updates happen in WhatsApp chat.
- **Multi-tenant** — each pharmacy and doctor practice is a separate tenant sharing one database. Row-level tenancy with `tenant_id` on every relevant model.
- **Number privacy** — patient WhatsApp numbers are Fernet-encrypted at rest and SHA-256 hashed for lookups. Pharmacies and doctors only ever see an alias (e.g. `P-4821`). Real numbers are visible only in the super admin panel, and every access is logged.
- **Dual registration** — patients can register via WhatsApp (State A), via the web app (State B), or link both (State C) with OTP confirmation on both sides.
- **Geo-routing** — incoming orders are routed to the nearest approved pharmacy using Haversine distance (PostGIS-ready). Doctor routing assigns the first available doctor.
- **Async tasks** — all WhatsApp outbound messages, OTP delivery, geocoding, and call brokering run as Django-Q2 tasks so the webhook returns 200 in under 5 seconds. In development (`DEBUG=True`) tasks run synchronously — no worker needed.
- **Doctor WhatsApp notifications** — when a patient joins the consultation queue, all available doctors receive a WhatsApp button message. Tapping "Accept patient" in WhatsApp assigns the session; a race condition check prevents double-accepts.
- **Account linking** — patients can link their web account to WhatsApp from either side. Web-initiated flow sends an OTP to WhatsApp; WA-initiated flow lets patients type a link code in chat and the state machine intercepts it.
- **Tenant self-registration** — pharmacies and doctor practices can register at `/onboard/register/`, upload KYC documents, and wait for admin approval. No manual DB entry required.
- **Rate limiting** — webhook, all OTP endpoints, admin login, and platform login are IP-rate-limited via `django-ratelimit`.
- **HTML email** — transactional emails (OTP verification) use a responsive HTML template with plain-text fallback.

---

## Project structure

```
oyatalk/
│
├── config/                      # Django project config
│   ├── settings.py              # All settings, env-driven
│   ├── urls.py                  # Root URL routing (includes homepage)
│   ├── wsgi.py
│   └── asgi.py
│
├── patients/                    # Patient identity and web auth
│   ├── models.py                # Patient, PatientAuth, OTPToken,
│   │                            #   AccountLinkRequest, PatientSession
│   ├── views.py                 # Register, login (email + OTP),
│   │                            #   logout, dashboard, link WhatsApp,
│   │                            #   email verification
│   ├── urls.py
│   └── tests.py                 # Alias generation, number hashing, OTP logic
│
├── tenants/                     # Pharmacies, doctor practices, staff
│   ├── models.py                # Tenant, KYCDocument, PlatformUser
│   ├── views.py                 # Tenant self-registration + KYC upload
│   ├── urls.py
│   ├── tests.py                 # Password set/check, tenant defaults
│   └── management/
│       └── commands/
│           └── create_superadmin.py
│
├── whatsapp_bot/                # WhatsApp integration layer
│   ├── client.py                # Meta Cloud API wrapper (text, buttons,
│   │                            #   lists, location request, templates)
│   ├── state_machine.py         # Conversation state machine — all chat
│   │                            #   flows (registration, ordering, consult,
│   │                            #   account linking OTP interception)
│   ├── views.py                 # Webhook endpoint (GET verify + POST receive)
│   │                            #   Doctor message handling + accept flow
│   ├── tasks.py                 # Django-Q2 tasks: OTP delivery, order status
│   │                            #   notifications, call brokering, geocoding,
│   │                            #   doctor queue notification
│   ├── models.py                # Conversation, Message
│   ├── urls.py
│   └── tests.py                 # State machine greeting + name collection
│
├── orders/                      # Medication ordering
│   └── models.py                # MedicationOrder, OrderStatusUpdate
│
├── consults/                    # Doctor consultations
│   └── models.py                # ConsultSession
│
├── calls/                       # Voice and video call logging
│   └── models.py                # CallLog (both numbers encrypted)
│
├── dashboard/                   # Pharmacy and doctor web dashboards
│   ├── views.py                 # Platform login/logout, pharmacy order list,
│   │                            #   doctor queue + accept session,
│   │                            #   consult detail (save notes + close),
│   │                            #   queue status JSON polling endpoint
│   └── urls.py
│
├── admin_panel/                 # Super admin panel
│   ├── models.py                # AdminAuditLog
│   ├── views.py                 # Dashboard, KYC queue, tenant management,
│   │                            #   patient detail (real numbers), call logs,
│   │                            #   staff accounts (search + role filter),
│   │                            #   audit log — all views paginated
│   └── urls.py
│
├── templates/
│   ├── home.html                # Public homepage (hero, feature strip,
│   │                            #   portal cards, WhatsApp mockup)
│   ├── base.html                # Design system (CSS variables, components)
│   ├── base_auth.html           # Split-screen auth layout
│   │
│   ├── email/
│   │   ├── base.html            # Responsive HTML email shell
│   │   └── verify_email.html    # OTP verification email
│   │
│   ├── patients/
│   │   ├── register.html
│   │   ├── login.html           # Tabbed: email/password + WhatsApp OTP
│   │   ├── dashboard.html       # Patient overview, orders, consults
│   │   ├── link_whatsapp.html
│   │   └── verify_email.html
│   │
│   ├── dashboard/
│   │   ├── login.html           # Staff/doctor platform login
│   │   ├── base_dashboard.html  # Shared sidebar shell for staff
│   │   ├── pharmacy/
│   │   │   ├── home.html        # Order table with inline status actions
│   │   │   └── orders.html      # Filtered all-orders list with tab nav
│   │   └── doctor/
│   │       ├── home.html        # Queue, availability toggle, live polling
│   │       └── consult.html     # Full consult detail: reply, notes, close
│   │
│   ├── tenants/
│   │   ├── register.html        # Self-registration form (type switcher,
│   │   │                        #   KYC document upload)
│   │   └── register_success.html
│   │
│   └── admin_panel/
│       ├── base_admin.html      # Dark sidebar admin shell
│       ├── login.html
│       ├── dashboard.html       # KPI overview + alerts
│       ├── audit_log.html
│       ├── tenants/
│       │   ├── list.html        # Paginated, searchable tenant list
│       │   └── detail.html      # KYC docs + approve/reject/suspend
│       ├── kyc/
│       │   └── queue.html       # Pending documents review
│       ├── patients/
│       │   ├── list.html        # Paginated patient list
│       │   └── detail.html      # Decrypted real number shown here
│       ├── calls/
│       │   └── logs.html        # Both participant numbers decrypted
│       └── users/
│           └── list.html        # Paginated, searchable + role filter
│
├── requirements.txt
├── .env.example                 # All required environment variables
├── .gitignore
└── README.md                    # This file
```

---

## URL map

| Path | Who | What |
|---|---|---|
| `/` | Public | Homepage |
| `GET/POST /webhook/` | Meta Cloud API | WhatsApp message webhook |
| `/account/register/` | Patient | Web registration |
| `/account/login/` | Patient | Email/password or WhatsApp OTP |
| `/account/` | Patient | Dashboard (orders, consults) |
| `/account/link-whatsapp/` | Patient | Link WA number to web account |
| `/account/verify-email/` | Patient | Email OTP verification |
| `/dashboard/login/` | Staff / Doctor | Platform login |
| `/dashboard/logout/` | Staff / Doctor | Platform logout |
| `/dashboard/pharmacy/` | Pharmacy staff | Order management |
| `/dashboard/pharmacy/orders/` | Pharmacy staff | Full orders list with filters |
| `/dashboard/doctor/` | Doctor | Queue, consult, reply |
| `/dashboard/doctor/queue-status/` | Doctor (polling) | JSON queue count for live updates |
| `/dashboard/doctor/consult/<id>/` | Doctor | Consult detail: notes, close session |
| `/onboard/register/` | Public | Tenant self-registration + KYC upload |
| `/onboard/register/success/` | Public | Post-registration confirmation |
| `/admin/` | Super admin | Overview + KPI |
| `/admin/kyc/` | Super admin | KYC document queue |
| `/admin/tenants/` | Super admin | All tenants |
| `/admin/patients/` | Super admin | All patients (real numbers) |
| `/admin/calls/` | Super admin | Call logs (decrypted numbers) |
| `/admin/users/` | Super admin | Staff account management |
| `/admin/audit/` | Super admin | Full audit log |

---

## Data models

### Patient — three states
| State | Description |
|---|---|
| A — WhatsApp only | Messaged platform, has alias + encrypted WA number, no web login |
| B — Web only | Registered on web, has email/password, no WA number yet |
| C — Fully linked | Both WA number and web auth, full dashboard access |

### Key design decisions
- `wa_number_encrypted` — Fernet symmetric encryption, key in env
- `wa_number_hash` — SHA-256 of normalised number, used for fast lookups without decrypting
- `PatientAuth` — separate from `Patient` so auth method can evolve independently
- `OTPToken.purpose` — single table handles login, account linking, and email verification
- `AccountLinkRequest.web_confirmed + wa_confirmed` — both sides must confirm before merge
- `AdminAuditLog` — written on every sensitive admin action, immutable
- `KYCDocument.document_file` — local `FileField` in dev; swap to `django-storages` + S3 for production

---

## Setup (local dev)

### 1. Prerequisites
- Python 3.11+

No database server or message broker required for local development — SQLite and synchronous task execution are used by default.

### 2. Clone and install
```bash
cd oyatalk
python -m venv env
env\Scripts\activate        # Mac/Linux: source env/bin/activate
pip install -r requirements.txt
```

### 3. Environment
```bash
cp .env.example .env
```
Edit `.env` — minimum required values for local dev:
```
DJANGO_SECRET_KEY=<generate with: python -c "import secrets; print(secrets.token_urlsafe(50))">
FIELD_ENCRYPTION_KEY=<generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())">
WHATSAPP_VERIFY_TOKEN=any-string-you-choose
WHATSAPP_PHONE_NUMBER_ID=<from Meta dashboard>
WHATSAPP_ACCESS_TOKEN=<from Meta dashboard>
```

### 4. Database
```bash
python manage.py migrate
```

### 5. Create super admin
```bash
python manage.py create_superadmin --email admin@oyatalk.ng --name "Your Name" --password yourpassword
```
Or run interactively (prompts for each field):
```bash
python manage.py create_superadmin
```

### 6. Run services
```bash
# Terminal 1 — Django
python manage.py runserver

# Terminal 2 — expose webhook for Meta (dev only)
ngrok http 8000
# Copy the https URL → Meta dashboard → webhook URL: https://xxxx.ngrok.io/webhook/
```

In development (`DEBUG=True`) Django-Q2 tasks run synchronously in-process — no worker terminal needed.

### 7. Run tests
```bash
python manage.py test patients tenants whatsapp_bot
```

---

## Running in production

Switch `settings.py` to PostgreSQL (set `DB_*` env vars) and start the task worker alongside your server:

```bash
# Terminal / systemd service — Django-Q2 worker
python manage.py qcluster
```

No Redis or additional broker service required. Django-Q2 uses the same PostgreSQL database as its task queue.

---

## Meta WhatsApp Cloud API setup

1. Go to [developers.facebook.com](https://developers.facebook.com) and create an app of type **Business**
2. Add the **WhatsApp** product to your app
3. Under WhatsApp → Configuration, set:
   - Webhook URL: `https://yourdomain.com/webhook/`
   - Verify token: must match `WHATSAPP_VERIFY_TOKEN` in your `.env`
   - Subscribe to: `messages`
4. Copy your **Phone Number ID** and **Permanent Access Token** into `.env`
5. To go live you need a verified Meta Business Account and an approved WhatsApp Business phone number

---

## What is left to build

### Medium priority

- [ ] **PostGIS upgrade** — current geo-routing uses Python Haversine (works fine for MVP). Upgrade `Tenant.location` to `django.contrib.gis.db.models.PointField` and use `ST_Distance` for production-scale routing.
- [ ] **Doctor availability WebSocket** — currently doctors poll `/dashboard/doctor/queue-status/` via JS interval. Add Django Channels for real-time push instead of polling.
- [ ] **WhatsApp message templates** — order confirmation, status updates, and OTP messages must be pre-approved by Meta before sending to users outside the 24-hour window. Submit templates in Meta Business Manager.
- [ ] **File storage for KYC in production** — `KYCDocument.document_file` uses local `FileField`. Wire `django-storages` + S3 or Cloudinary for production file storage.

### Lower priority (pre-launch polish)

- [ ] **Prescription PDF** — doctor's prescription is stored as plain text. Generate a signed PDF with patient alias, medication, dosage, and doctor name.
- [ ] **Order delivery flow** — delivery address collection and dispatch tracking (currently pickup-focused).
- [ ] **Call recording storage** — `CallLog.recording_url` is stored but recording retrieval from Meta is not implemented.
- [ ] **Docker / docker-compose** — `docker-compose.yml` for local dev with PostgreSQL, Django, and Django-Q2 worker in one command.
- [ ] **Deployment guide** — Nginx config, Gunicorn setup, SSL, environment hardening, Django-Q2 worker as a systemd service.

---

## Environment variables reference

| Variable | Required | Description |
|---|---|---|
| `DJANGO_SECRET_KEY` | ✅ | Django secret key — generate fresh, never commit |
| `DEBUG` | ✅ | `True` for dev, `False` for production |
| `ALLOWED_HOSTS` | ✅ | Comma-separated, e.g. `oyatalk.ng,www.oyatalk.ng` |
| `DB_NAME` | prod only | PostgreSQL database name (SQLite used in dev) |
| `DB_USER` | prod only | PostgreSQL user |
| `DB_PASSWORD` | prod only | PostgreSQL password |
| `DB_HOST` | prod only | PostgreSQL host (default: `localhost`) |
| `DB_PORT` | | PostgreSQL port (default: `5432`) |
| `FIELD_ENCRYPTION_KEY` | ✅ | Fernet key for WA number encryption — generate once, never rotate without migrating data |
| `WHATSAPP_VERIFY_TOKEN` | ✅ | Token you choose — must match Meta webhook config |
| `WHATSAPP_PHONE_NUMBER_ID` | ✅ | From Meta WhatsApp dashboard |
| `WHATSAPP_ACCESS_TOKEN` | ✅ | Permanent access token from Meta |
| `EMAIL_HOST` | | SMTP host for transactional email |
| `EMAIL_HOST_USER` | | SMTP username |
| `EMAIL_HOST_PASSWORD` | | SMTP password |
| `DEFAULT_FROM_EMAIL` | | Sender address, e.g. `hello@oyatalk.ng` |

---

## Tech stack

| Layer | Technology |
|---|---|
| Backend framework | Django 5.0 |
| Database (dev) | SQLite |
| Database (prod) | PostgreSQL |
| Async tasks | Django-Q2 (DB-backed, no Redis required) |
| WhatsApp API | Meta WhatsApp Cloud API (v19) |
| Number encryption | `cryptography` (Fernet) |
| Rate limiting | `django-ratelimit` |
| File storage | Local `FileField` (dev) → `django-storages` + S3/Cloudinary (prod) |
| Frontend | Django templates + vanilla CSS (no JS framework) |
| Geo-routing | Haversine (Python) → upgrade to PostGIS |
| Deployment target | Ubuntu 24 + Nginx + Gunicorn |
