import os
from pathlib import Path
import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-secret-key")
DEBUG = os.environ.get("DEBUG", "True") == "True"
ALLOWED_HOSTS = os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
if DEBUG:
    ALLOWED_HOSTS = ["*"]  # accept any host in dev (ngrok URL changes every restart)

INSTALLED_APPS = [
    "daphne",  # must be first — replaces runserver with ASGI for WebSocket support
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    # Project apps
    "patients",
    "tenants",
    "whatsapp_bot",
    "orders",
    "consults",
    "calls",
    "dashboard",
    "admin_panel",
    "django_q",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Channel layer — InMemoryChannelLayer works for dev and single-worker prod.
# For multi-process production (gunicorn workers > 1), swap for channels_redis:
#   pip install channels-redis
#   "BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [REDIS_URL]}
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    }
}

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Django-Q2
Q_CLUSTER = {
    "name": "oyatalk",
    "workers": 2,
    "timeout": 60,
    "retry": 120,
    "orm": "default",
    "sync": DEBUG,  # runs tasks synchronously in dev — no worker needed
}

# Static & Media
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True

# -----------------------------------------------------------------------
# Security — field-level encryption key for WA numbers
# Generate with: from cryptography.fernet import Fernet; Fernet.generate_key()
# -----------------------------------------------------------------------
FIELD_ENCRYPTION_KEY = os.environ.get("FIELD_ENCRYPTION_KEY", "")

# -----------------------------------------------------------------------
# Termii
# -----------------------------------------------------------------------
TERMII_API_KEY  = os.environ.get("TERMII_API_KEY", "")
TERMII_DEVICE_ID = os.environ.get("TERMII_DEVICE_ID", "")
TERMII_BASE_URL  = os.environ.get("TERMII_BASE_URL", "https://api.ng.termii.com")

# -----------------------------------------------------------------------
# OTP settings
# -----------------------------------------------------------------------
OTP_EXPIRY_MINUTES = 10
OTP_LENGTH = 6
ACCOUNT_LINK_EXPIRY_HOURS = 24

# -----------------------------------------------------------------------
# Session (web app — patients)
# -----------------------------------------------------------------------
PATIENT_SESSION_EXPIRY_DAYS = 30

# -----------------------------------------------------------------------
# Email (transactional)
# -----------------------------------------------------------------------
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", 587))
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@oyatalk.ng")
