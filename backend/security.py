from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from math import ceil
from time import monotonic

from flask import Flask, Response, abort, current_app, redirect, request, session
from flask_login import current_user
from flask.sessions import SecureCookieSessionInterface, SessionMixin
from werkzeug.exceptions import TooManyRequests
from werkzeug.middleware.proxy_fix import ProxyFix

from Blueprints.document_requests.limits import MAX_REQUEST_BYTES
from Blueprints.main.seo_helpers import PRIVATE_PATH_PREFIXES
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import (
    BYTES_PER_MB,
    MULTI_FILE_LIMITS,
    UPLOAD_LIMITS_MB,
    get_plan_name,
)

CSRF_FIELD_NAME = "_csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
CSRF_SESSION_KEY = "_boost_csrf_token"
LOGIN_SESSION_KEY = "_user_id"
CSRF_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
SAFE_METHODS = {"GET", "HEAD"}
CANONICAL_HOSTNAME = "boostconvert.com.br"
PUBLIC_HOSTNAMES = {CANONICAL_HOSTNAME, f"www.{CANONICAL_HOSTNAME}"}
CSRF_EXEMPT_ENDPOINTS = {"billing.mercado_pago_webhook"}
MERCADO_PAGO_CHECKOUT_ORIGINS = "https://www.mercadopago.com.br https://sandbox.mercadopago.com.br"

DRIVE_PICKER_ENDPOINTS = frozenset({"home.home", "home.converter_tool"})
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files/"


@dataclass(frozen=True)
class RateLimitRule:
    max_requests: int
    window_seconds: int


RATE_LIMIT_HITS: dict[str, list[float]] = {}
RATE_LIMIT_LOCK = threading.Lock()
RATE_LIMIT_PURGE_SIZE = 5000
RATE_LIMIT_LONGEST_WINDOW_SECONDS = 900
LOGIN_ENDPOINT = "auth.login"
LOGIN_EMAIL_FIELD = "nomeForm"
LOGIN_ACCOUNT_RATE_LIMIT = RateLimitRule(5, 300)
PASSWORD_RESET_ENDPOINT = "password_reset.request_link"
PASSWORD_RESET_EMAIL_RATE_LIMIT = RateLimitRule(3, 900)
AUTH_RATE_LIMITS = {
    LOGIN_ENDPOINT: RateLimitRule(60, 300),
    "auth.registrar": RateLimitRule(40, 300),
    PASSWORD_RESET_ENDPOINT: RateLimitRule(10, 900),
    "password_reset.choose_password": RateLimitRule(20, 300),
}
ENDPOINT_RATE_LIMITS = {
    "home.conversion_download": RateLimitRule(120, 60),
    "home.conversion_batch_download": RateLimitRule(60, 60),
    "billing.start_checkout": RateLimitRule(10, 60),
    "billing.start_team_checkout": RateLimitRule(10, 60),
    "teams.add_seats": RateLimitRule(10, 60),
    "teams.invite": RateLimitRule(20, 300),
    "teams.resend_invite": RateLimitRule(20, 300),
    "document_requests.create": RateLimitRule(20, 300),
    "document_requests.download": RateLimitRule(10, 60),
    "document_requests.send_page": RateLimitRule(120, 60),
    "document_requests.receive": RateLimitRule(120, 60),
    "document_requests.remove": RateLimitRule(120, 60),
    "document_requests.finish": RateLimitRule(10, 60),
    "billing.payment_return": RateLimitRule(20, 60),
    "billing.checkout_status": RateLimitRule(120, 60),
    "billing.mercado_pago_webhook": RateLimitRule(120, 60),
}
CONVERSION_PATH_PREFIX = "/convert/"
CONVERSION_RATE_LIMIT_KEY = "convert"
CONVERSION_RATE_LIMIT = RateLimitRule(60, 60)
JOB_PATH_PREFIX = "/conversions/"
DOCUMENT_UPLOAD_ENDPOINT = "document_requests.receive"
SENDER_PATH_PREFIX = "/enviar/"
PRIVATE_FILE_PATH_PREFIXES = (JOB_PATH_PREFIX, SENDER_PATH_PREFIX, "/pedidos")
SMALL_REQUEST_BYTES = BYTES_PER_MB
UPLOAD_OVERHEAD_BYTES = 10 * BYTES_PER_MB
SESSIONLESS_ENDPOINTS = frozenset({"static", "stylesheet", "languages.browser_messages"})


class AssetAwareSessionInterface(SecureCookieSessionInterface):
    def should_set_cookie(self, app: Flask, session: SessionMixin) -> bool:
        if request.endpoint in SESSIONLESS_ENDPOINTS:
            return False

        return super().should_set_cookie(app, session)

    def get_expiration_time(self, app: Flask, session: SessionMixin) -> datetime | None:
        if not session.permanent or LOGIN_SESSION_KEY in session:
            return super().get_expiration_time(app, session)

        return datetime.now(timezone.utc) + app.config["VISITOR_SESSION_LIFETIME"]


def init_security(app: Flask) -> None:
    configure_proxy_fix(app)
    app.session_interface = AssetAwareSessionInterface()
    app.context_processor(inject_csrf_helpers)
    app.before_request(enforce_canonical_origin)
    app.before_request(mark_session_permanent)
    app.before_request(limit_request_size)
    app.before_request(enforce_rate_limit)
    app.before_request(enforce_csrf_token)
    app.after_request(apply_security_headers)


def enforce_canonical_origin() -> Response | None:
    if not current_app.config.get("FORCE_HTTPS"):
        return None

    hostname = (request.host.split(":", 1)[0] or "").lower()

    if hostname not in PUBLIC_HOSTNAMES:
        return None

    if request.scheme == "https" and hostname == CANONICAL_HOSTNAME:
        return None

    target = f"https://{CANONICAL_HOSTNAME}{request.full_path.rstrip('?')}"

    return redirect(target, code=301 if request.method in SAFE_METHODS else 308)


def configure_proxy_fix(app: Flask) -> None:
    if not app.config.get("TRUST_PROXY_HEADERS"):
        return

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)


def inject_csrf_helpers() -> dict[str, object]:
    return {"csrf_token": get_csrf_token, "csrf_field_name": CSRF_FIELD_NAME}


def get_csrf_token() -> str:
    token = session.get(CSRF_SESSION_KEY)

    if isinstance(token, str) and len(token) >= 32:
        return token

    token = secrets.token_urlsafe(32)
    session[CSRF_SESSION_KEY] = token

    return token


def mark_session_permanent() -> None:
    if request.endpoint in SESSIONLESS_ENDPOINTS or request.path in {"/favicon.ico"}:
        return

    if current_app.config.get("SESSION_PERMANENT", True):
        session.permanent = True


def limit_request_size() -> None:
    if request.method not in CSRF_METHODS:
        return

    general_limit = current_app.config["MAX_CONTENT_LENGTH"]
    request.max_content_length = min(general_limit, get_request_size_limit())


def get_request_size_limit() -> int:
    if request.endpoint == DOCUMENT_UPLOAD_ENDPOINT:
        return MAX_REQUEST_BYTES + UPLOAD_OVERHEAD_BYTES

    if not request.path.startswith(CONVERSION_PATH_PREFIX):
        return SMALL_REQUEST_BYTES

    plan = get_plan_name(current_user if current_user.is_authenticated else None)
    largest_file_mb = max(UPLOAD_LIMITS_MB[plan].values())

    return largest_file_mb * MULTI_FILE_LIMITS[plan] * BYTES_PER_MB + UPLOAD_OVERHEAD_BYTES


def enforce_csrf_token() -> None:
    if not is_csrf_required():
        return

    expected_token = session.get(CSRF_SESSION_KEY, "")
    submitted_token = get_submitted_csrf_token()

    if not is_valid_csrf_pair(expected_token, submitted_token):
        abort(400)


def is_csrf_required() -> bool:
    if not current_app.config.get("CSRF_ENABLED", True):
        return False

    if request.endpoint in CSRF_EXEMPT_ENDPOINTS:
        return False

    return request.method in CSRF_METHODS


def get_submitted_csrf_token() -> str:
    form_token = request.form.get(CSRF_FIELD_NAME, "")

    if form_token:
        return form_token

    return request.headers.get(CSRF_HEADER_NAME, "")


def is_valid_csrf_pair(expected_token: object, submitted_token: str) -> bool:
    if not isinstance(expected_token, str) or not submitted_token:
        return False

    return hmac.compare_digest(expected_token, submitted_token)


def enforce_rate_limit() -> None:
    rule = get_rate_limit_rule()

    if rule is None or not current_app.config.get("RATE_LIMIT_ENABLED", True):
        return

    count_rate_limit_hit(get_rate_limit_key(), rule)

    if request.method == "POST" and request.endpoint == LOGIN_ENDPOINT:
        count_rate_limit_hit(get_login_account_key(), LOGIN_ACCOUNT_RATE_LIMIT)

    if request.method == "POST" and request.endpoint == PASSWORD_RESET_ENDPOINT:
        count_rate_limit_hit(get_password_reset_email_key(), PASSWORD_RESET_EMAIL_RATE_LIMIT)


def count_rate_limit_hit(key: str, rule: RateLimitRule) -> None:
    now = monotonic()

    with RATE_LIMIT_LOCK:
        purge_expired_rate_limit_hits(now)
        hits = get_recent_rate_limit_hits(key, rule.window_seconds, now)

        if len(hits) >= rule.max_requests:
            raise_rate_limit(hits, rule.window_seconds, now)

        hits.append(now)


def purge_expired_rate_limit_hits(now: float) -> None:
    if len(RATE_LIMIT_HITS) < RATE_LIMIT_PURGE_SIZE:
        return

    cutoff = now - RATE_LIMIT_LONGEST_WINDOW_SECONDS
    expired_keys = [key for key, hits in RATE_LIMIT_HITS.items() if not hits or hits[-1] < cutoff]

    for key in expired_keys:
        del RATE_LIMIT_HITS[key]


def get_rate_limit_rule() -> RateLimitRule | None:
    if request.method == "POST" and request.endpoint in AUTH_RATE_LIMITS:
        return AUTH_RATE_LIMITS[request.endpoint]

    if request.method == "POST" and request.path.startswith(CONVERSION_PATH_PREFIX):
        return CONVERSION_RATE_LIMIT

    return ENDPOINT_RATE_LIMITS.get(request.endpoint or "")


def get_rate_limit_key() -> str:
    address = request.remote_addr or "unknown"

    if request.path.startswith(CONVERSION_PATH_PREFIX):
        address = f"user-{current_user.id}" if current_user.is_authenticated else address
        return f"{address}:{CONVERSION_RATE_LIMIT_KEY}"

    return f"{address}:{request.endpoint}"


def get_login_account_key() -> str:
    return f"{get_rate_limit_key()}:{get_submitted_email_digest()}"


def get_password_reset_email_key() -> str:
    return f"{PASSWORD_RESET_ENDPOINT}:{get_submitted_email_digest()}"


def get_submitted_email_digest() -> str:
    email = request.form.get(LOGIN_EMAIL_FIELD, "").replace("\x00", "").strip().lower()

    return hashlib.sha256(email.encode("utf-8", "replace")).hexdigest()


def get_recent_rate_limit_hits(
    key: str,
    window_seconds: int,
    now: float | None = None,
) -> list[float]:
    now = monotonic() if now is None else now
    cutoff = now - window_seconds
    hits = [hit for hit in RATE_LIMIT_HITS.get(key, []) if hit >= cutoff]
    RATE_LIMIT_HITS[key] = hits

    return hits


def raise_rate_limit(hits: list[float], window_seconds: int, now: float) -> None:
    retry_after = max(1, ceil((hits[0] + window_seconds) - now))
    current_app.logger.warning(
        "rate_limit_exceeded endpoint=%s retry_after=%s",
        request.endpoint,
        retry_after,
    )

    raise TooManyRequests(retry_after=retry_after)


def clear_rate_limit_state() -> None:
    RATE_LIMIT_HITS.clear()


def apply_security_headers(response: Response) -> Response:
    response.headers.setdefault(
        "Content-Security-Policy", build_content_security_policy()
    )
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", get_referrer_policy())
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )

    if request.path.startswith(PRIVATE_FILE_PATH_PREFIXES):
        response.headers.setdefault("Cache-Control", "private, no-store")

    if should_noindex_response(response):
        response.headers.setdefault("X-Robots-Tag", "noindex, follow, noarchive")

    if current_app.config.get("FORCE_HTTPS"):
        response.headers.setdefault("Strict-Transport-Security", build_hsts_header())

    return response


def get_referrer_policy() -> str:
    if request.path.startswith(SENDER_PATH_PREFIX):
        return "same-origin"

    return "strict-origin-when-cross-origin"


def should_noindex_response(response: Response) -> bool:
    if response.status_code >= 400:
        return True

    path = request.path.rstrip("/") or "/"

    return any(
        path == prefix.rstrip("/") or path.startswith(f"{prefix.rstrip('/')}/")
        for prefix in PRIVATE_PATH_PREFIXES
    )


def build_content_security_policy() -> str:
    directives = [
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline' https://api.fontshare.com",
        "img-src 'self' data: blob: https://lh3.googleusercontent.com",
        "font-src 'self' data: https://cdn.fontshare.com",
        "media-src 'self' blob:",
        f"connect-src {get_connect_sources()}",
        "object-src 'none'",
        "frame-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        f"form-action 'self' {MERCADO_PAGO_CHECKOUT_ORIGINS}",
    ]

    return "; ".join(directives)


def get_connect_sources() -> str:
    if current_app.config["DRIVE_PICKER"].enabled and request.endpoint in DRIVE_PICKER_ENDPOINTS:
        return f"'self' {DRIVE_FILES_URL}"

    return "'self'"


def build_hsts_header() -> str:
    max_age = int(current_app.config.get("HSTS_MAX_AGE_SECONDS", 31536000))

    return f"max-age={max_age}; includeSubDomains"
