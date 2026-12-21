import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get(
    "DJANGO_SECRET_KEY",
    "dev-only-unsafe-secret-key-change-in-portainer-environment",
)
DEBUG = os.environ.get("DJANGO_DEBUG", "false").strip().lower() in ("1", "true", "yes")

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "horeca.skywolfecosystem.com,localhost,127.0.0.1").split(",")
    if h.strip()
]

CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "https://horeca.skywolfecosystem.com").split(",")
    if o.strip()
]

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "channels",
    "relay",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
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
        "DIRS": [],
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

if os.environ.get("POSTGRES_HOST"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "skywolf_horeca_relay"),
            "USER": os.environ.get("POSTGRES_USER", "skywolf"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "skywolf"),
            "HOST": os.environ.get("POSTGRES_HOST", "db"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

REDIS_URL = os.environ.get("REDIS_URL", "")
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [REDIS_URL]},
        }
    }
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
else:
    CHANNEL_LAYERS = {
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
    }
    CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    }

LANGUAGE_CODE = "tr-tr"
TIME_ZONE = "Europe/Istanbul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_ROOT = BASE_DIR / "pwa_dist"
WHITENOISE_INDEX_FILE = True
STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- SkyWolf HORECA Relay Settings ---
_raw_lic_url = os.environ.get("SKYWOLF_LICENSE_API_URL", "https://skywolfecosystem.com").strip().rstrip("/")
if not _raw_lic_url or "api.skywolfecosystem.com" in _raw_lic_url.lower():
    _raw_lic_url = "https://skywolfecosystem.com"
SKYWOLF_LICENSE_API_URL = _raw_lic_url
SKYWOLF_APP_CODE = os.environ.get("SKYWOLF_APP_CODE", "skywolf-horeca").strip()
RELAY_REQUIRE_LICENSE = os.environ.get("RELAY_REQUIRE_LICENSE", "true").strip().lower() in ("1", "true", "yes")
RELAY_REQUIRED_MODULE = os.environ.get("RELAY_REQUIRED_MODULE", "").strip().upper()
RELAY_MAX_SNAPSHOT_BYTES = int(os.environ.get("RELAY_MAX_SNAPSHOT_MB", "64")) * 1024 * 1024
RELAY_HOST_ONLINE_TTL_SEC = int(os.environ.get("RELAY_HOST_ONLINE_TTL_SEC", "15"))
RELAY_APP_VERSION = os.environ.get("RELAY_APP_VERSION", "1.0.1").strip()
RELAY_SNAPSHOT_DIR = BASE_DIR / "snapshots"
RELAY_SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
DATA_UPLOAD_MAX_MEMORY_SIZE = RELAY_MAX_SNAPSHOT_BYTES + (2 * 1024 * 1024)

# --- Cloudflare R2 Encrypted Cloud Backup Settings ---
R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID", "").strip()
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "").strip()
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
R2_BUCKET_NAME = os.environ.get("R2_BUCKET_NAME", "").strip()
R2_PRESIGNED_EXPIRES_SEC = int(os.environ.get("R2_PRESIGNED_EXPIRES_SEC", "300"))
R2_RETENTION_DAYS = int(os.environ.get("R2_RETENTION_DAYS", "30"))
