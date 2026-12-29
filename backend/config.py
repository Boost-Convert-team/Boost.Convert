import os
import secrets
from datetime import timedelta
from pathlib import Path

from sqlalchemy.engine import URL

from Blueprints.auth.mail_settings import MailSettings
from Blueprints.billing.settings import MercadoPagoSettings
from Blueprints.main.drive_settings import DrivePickerSettings

BASE_DIR = Path(__file__).resolve().parent
SIXTY_DAYS_IN_MINUTES = 60 * 24 * 60
DEFAULT_DATABASE_URI = (
    f"sqlite:///{(BASE_DIR / 'instance' / 'boost_converter_dev.sqlite').as_posix()}"
)


def normalize_database_uri(uri: str) -> str:
    uri = uri.strip()

    if uri.startswith("postgres://"):
        return f"postgresql+psycopg://{uri.removeprefix('postgres://')}"

    if uri.startswith("postgresql://"):
        return f"postgresql+psycopg://{uri.removeprefix('postgresql://')}"

    sqlite_prefix = "sqlite:///"

    if uri == "sqlite:///:memory:" or not uri.startswith(sqlite_prefix):
        return uri

    path_text = uri.removeprefix(sqlite_prefix)

    if Path(path_text).is_absolute() or path_text.startswith(("/", "\\")):
        return uri

    db_path = Path(path_text)

    if len(db_path.parts) == 1:
        db_path = Path("instance") / db_path

    return f"sqlite:///{(BASE_DIR / db_path).as_posix()}"


def build_postgres_uri_from_env() -> str | None:
    host = os.getenv("POSTGRES_HOST") or os.getenv("PGHOST")
    database = os.getenv("POSTGRES_DB") or os.getenv("PGDATABASE")
    username = os.getenv("POSTGRES_USER") or os.getenv("PGUSER")
    password = os.getenv("POSTGRES_PASSWORD") or os.getenv("PGPASSWORD")

    if not all([host, database, username, password]):
        return None

    query = {}
    sslmode = os.getenv("POSTGRES_SSLMODE") or os.getenv("PGSSLMODE")

    if sslmode:
        query["sslmode"] = sslmode

    url = URL.create(
        "postgresql+psycopg",
        username=username,
        password=password,
        host=host,
        port=int(os.getenv("POSTGRES_PORT") or os.getenv("PGPORT") or "5432"),
        database=database,
        query=query,
    )

    return url.render_as_string(hide_password=False)


def get_database_uri() -> str:
    configured_uri = (
        os.getenv("DATABASE_URL")
        or os.getenv("SQLALCHEMY_DATABASE_URI")
        or build_postgres_uri_from_env()
    )

    return (
        normalize_database_uri(configured_uri)
        if configured_uri
        else DEFAULT_DATABASE_URI
    )


def get_sqlalchemy_engine_options(database_uri: str) -> dict[str, object]:
    if database_uri.startswith("postgresql"):
        return {"pool_pre_ping": True}

    return {}


def get_bool_env(name: str, default: bool = False) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    return value.strip().lower() in {"1", "true", "yes", "on"}


def get_optional_bool_env(name: str) -> bool | None:
    return None if os.getenv(name) is None else get_bool_env(name)


def get_int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def get_secret_key() -> str:
    secret_key = os.getenv("SECRET_KEY")
    environment = get_app_environment()

    if secret_key:
        if is_weak_secret_key(secret_key):
            raise RuntimeError(
                "SECRET_KEY insegura: valor fraco; esperado segredo aleatorio com pelo menos 32 caracteres."
            )

        return secret_key

    if environment in {"production", "prod"}:
        raise RuntimeError("SECRET_KEY precisa ser configurado em producao.")

    return secrets.token_urlsafe(32)


def get_app_environment() -> str:
    return (os.getenv("APP_ENV") or os.getenv("FLASK_ENV") or "development").lower()


def is_production_environment() -> bool:
    return get_app_environment() in {"production", "prod"}


def is_weak_secret_key(secret_key: str) -> bool:
    weak_values = {"dev", "development", "secret", "change-me", "changeme", "boost"}

    return len(secret_key.strip()) < 32 or secret_key.strip().lower() in weak_values


class Config:
    APP_ENV = get_app_environment()
    SECRET_KEY = get_secret_key()
    SQLALCHEMY_DATABASE_URI = get_database_uri()
    SQLALCHEMY_ENGINE_OPTIONS = get_sqlalchemy_engine_options(SQLALCHEMY_DATABASE_URI)
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_UPLOAD_MB", "2048")) * 1024 * 1024
    FORCE_HTTPS = get_bool_env("FORCE_HTTPS", is_production_environment())
    PREFERRED_URL_SCHEME = "https" if FORCE_HTTPS else "http"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = get_bool_env("SESSION_COOKIE_SECURE", FORCE_HTTPS)
    PERMANENT_SESSION_LIFETIME = timedelta(
        minutes=get_int_env("SESSION_LIFETIME_MINUTES", SIXTY_DAYS_IN_MINUTES)
    )
    VISITOR_SESSION_LIFETIME = timedelta(hours=24)
    SESSION_PERMANENT = get_bool_env("SESSION_PERMANENT", True)
    TRUST_PROXY_HEADERS = get_bool_env(
        "TRUST_PROXY_HEADERS", is_production_environment()
    )
    CSRF_ENABLED = get_bool_env("CSRF_ENABLED", True)
    RATE_LIMIT_ENABLED = get_bool_env("RATE_LIMIT_ENABLED", True)
    HSTS_MAX_AGE_SECONDS = get_int_env("HSTS_MAX_AGE_SECONDS", 31536000)
    SEND_FILE_MAX_AGE_DEFAULT = timedelta(days=365)
    CONVERSION_FILE_RETENTION_MINUTES = get_int_env(
        "CONVERSION_FILE_RETENTION_MINUTES", 15
    )
    CONVERSION_CLEANUP_INTERVAL_MINUTES = get_int_env(
        "CONVERSION_CLEANUP_INTERVAL_MINUTES", 1
    )
    CONVERSION_ISOLATION = get_optional_bool_env("CONVERSION_ISOLATION")
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
    GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
    GOOGLE_REDIRECT_URI = os.getenv(
        "GOOGLE_REDIRECT_URI",
        "http://localhost:5001/login/google/callback",
    )
    DRIVE_PICKER = DrivePickerSettings.from_env()
    MERCADOPAGO = MercadoPagoSettings.from_env()
    MAIL = MailSettings.from_env()


def should_auto_create_db() -> bool:
    return os.getenv("AUTO_CREATE_DB") == "1"
