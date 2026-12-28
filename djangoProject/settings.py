"""
Configuración del proyecto.

Todo lo que cambia entre entornos (claves, base de datos, dominio, correo)
se lee de variables de entorno. En local se pueden definir en un archivo
.env (ver .env.example); en producción se definen en el panel del proveedor.
"""

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# Carga opcional de .env en desarrollo (no se usa en producción).
try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass


def env_bool(nombre, por_defecto=False):
    valor = os.getenv(nombre)
    if valor is None:
        return por_defecto
    return valor.strip().lower() in {"1", "true", "yes", "si", "sí", "on"}


def env_list(nombre, por_defecto=""):
    return [v.strip() for v in os.getenv(nombre, por_defecto).split(",") if v.strip()]


# --------------------------------------------------------------------------
# Seguridad básica
# --------------------------------------------------------------------------
DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        # Solo para desarrollo local; nunca se usa con DEBUG=False.
        SECRET_KEY = "solo-para-desarrollo-local-no-usar-en-produccion"
    else:
        raise ImproperlyConfigured("Falta la variable de entorno DJANGO_SECRET_KEY.")

ALLOWED_HOSTS = env_list(
    "DJANGO_ALLOWED_HOSTS",
    "localhost,127.0.0.1" if DEBUG else "",
)

# Orígenes de confianza para formularios con CSRF (incluir https://).
# Ejemplo: https://codigomascotasqr.me,https://www.codigomascotasqr.me
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# Dominio público con el que se generan las URL de las placas QR.
# Si no se define, se usa el dominio de la petición actual.
SITE_URL = os.getenv("SITE_URL", "").rstrip("/")

# --------------------------------------------------------------------------
# Aplicaciones
# --------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "empresa",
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

ROOT_URLCONF = "djangoProject.urls"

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
                "empresa.context_processors.sitio",
            ],
        },
    },
]

WSGI_APPLICATION = "djangoProject.wsgi.application"

# --------------------------------------------------------------------------
# Base de datos
# --------------------------------------------------------------------------
# En producción (Heroku) se usa DATABASE_URL. En local se puede usar
# DATABASE_URL o las variables DB_* de siempre.
if os.getenv("DATABASE_URL"):
    DATABASES = {
        "default": dj_database_url.config(
            conn_max_age=600,
            conn_health_checks=True,
            ssl_require=env_bool("DATABASE_SSL_REQUIRE", not DEBUG),
        )
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DB_NAME", "mascotas_db"),
            "USER": os.getenv("DB_USER", "postgres"),
            "PASSWORD": os.getenv("DB_PASSWORD", ""),
            "HOST": os.getenv("DB_HOST", "localhost"),
            "PORT": os.getenv("DB_PORT", "5432"),
        }
    }

# --------------------------------------------------------------------------
# Contraseñas
# --------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --------------------------------------------------------------------------
# Idioma y zona horaria
# --------------------------------------------------------------------------
LANGUAGE_CODE = "es-mx"
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------
# Archivos estáticos (WhiteNoise) y archivos subidos
# --------------------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Fotos en Cloudflare R2 (compatible con S3) cuando sus variables existen;
# si no, en el disco local, como en desarrollo.
R2_BUCKET = os.getenv("R2_BUCKET", "")
if R2_BUCKET:
    R2_ENDPOINT_URL = os.getenv("R2_ENDPOINT_URL") or (
        f"https://{os.getenv('R2_ACCOUNT_ID', '')}.r2.cloudflarestorage.com"
    )
    ALMACEN_FOTOS = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": R2_BUCKET,
            "endpoint_url": R2_ENDPOINT_URL,
            "access_key": os.getenv("R2_ACCESS_KEY_ID"),
            "secret_key": os.getenv("R2_SECRET_ACCESS_KEY"),
            "region_name": "auto",
            "signature_version": "s3v4",
            "default_acl": None,
            # El bucket es privado: cada foto se muestra con un enlace firmado
            # que caduca en una hora.
            "querystring_auth": True,
            "querystring_expire": 3600,
            "file_overwrite": False,
        },
    }
else:
    ALMACEN_FOTOS = {"BACKEND": "django.core.files.storage.FileSystemStorage"}

STORAGES = {
    "default": ALMACEN_FOTOS,
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# Servir /media/ desde Django solo tiene sentido con fotos en disco local.
# En Heroku el disco no es persistente: ahí las fotos van a R2.
SERVE_MEDIA = env_bool("DJANGO_SERVE_MEDIA", DEBUG) and not R2_BUCKET

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------
# Autenticación
# --------------------------------------------------------------------------
LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/admin-panel/"
LOGOUT_REDIRECT_URL = "/"

# --------------------------------------------------------------------------
# Correo. Sin EMAIL_HOST_USER, en desarrollo se escribe en la consola; en
# producción los avisos esperan en la cola y el panel dice qué falta.
# --------------------------------------------------------------------------
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
if EMAIL_HOST_USER and EMAIL_HOST_PASSWORD:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
    EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER or "no-responder@localhost")
EMAIL_TIMEOUT = 10

# --------------------------------------------------------------------------
# Datos públicos del servicio y avisos
# --------------------------------------------------------------------------
# WhatsApp del equipo: solo dígitos con lada de país (52 para México).
# El valor por defecto es ficticio; el real se define en Heroku.
WHATSAPP_EQUIPO = "".join(c for c in os.getenv("WHATSAPP_EQUIPO", "525500000000") if c.isdigit())
PRECIO_PLACA = os.getenv("PRECIO_PLACA", "$150 MXN")

# Correos del equipo que reciben cada aviso, separados por comas.
ALERTAS_EMAIL = env_list("ALERTAS_EMAIL")

# Bot de Telegram para avisar al equipo (opcional).
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
# Grupo o canal abierto a vecinos: solo recibe datos que ya son públicos.
TELEGRAM_CHAT_DIFUSION = os.getenv("TELEGRAM_CHAT_DIFUSION", "")

# Minutos mínimos entre dos avisos del mismo tipo para la misma mascota,
# para no llenar el correo si alguien recarga la página.
AVISOS_MINUTOS_ENTRE_ESCANEOS = int(os.getenv("AVISOS_MINUTOS_ENTRE_ESCANEOS", "30"))

# Los avisos se guardan en la base y los envía un hilo aparte (empresa/cola.py)
# para no hacer esperar a quien escanea. Las pruebas lo desactivan para que se
# envíen en ese momento y poder revisarlos.
AVISOS_EN_SEGUNDO_PLANO = env_bool("AVISOS_EN_SEGUNDO_PLANO", True)

# --------------------------------------------------------------------------
# Endurecimiento para producción
# --------------------------------------------------------------------------
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS", "3600"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = False
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    X_FRAME_OPTIONS = "DENY"

# HSTS arranca con una hora y sin subdominios ni preload: el dominio aún es
# nuevo. Cuando todo funcione por HTTPS, subir DJANGO_HSTS_SECONDS y quitar
# estos dos avisos de la lista.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.getenv("DJANGO_LOG_LEVEL", "INFO")},
}
