from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from flask import Blueprint, Flask, redirect, request, session, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user, login_required, logout_user

from Blueprints.services.access.access_service import UpgradeRequiredError, as_utc, is_pro_user, utc_now
from extensions import db
from i18n.markers import translatable
from i18n.messages import translate
from models import AccountDevice, ConversionJob, Usuario, new_public_id
from security import CSRF_SESSION_KEY

devices_bp = Blueprint("devices", __name__)

DEVICE_SESSION_KEY = "_device"
MAX_DEVICES = 3
LAST_SEEN_PRECISION = timedelta(minutes=5)
IN_USE_WINDOW = timedelta(minutes=2)
LONGEST_CONVERSION = timedelta(hours=2)
PENDING_STATUSES = ("queued", "processing")
UNGUARDED_ENDPOINTS = frozenset(
    {
        "static",
        "stylesheet",
        "favicon",
        "health",
        "auth.logout",
        "languages.browser_messages",
        "languages.choose",
    }
)
DEVICE_REMOVED_MESSAGE = (
    f"Sua conta entrou em outro aparelho. Cada conta fica aberta em até {MAX_DEVICES}, "
    "então este saiu. Entre de novo para continuar."
)
ACCOUNT_IN_USE_MESSAGE = (
    "Sua conta PRO está em uso em outro aparelho agora. Espere 2 minutos e tente de novo. "
    "Para várias pessoas ao mesmo tempo, use o PRO Equipe."
)
UNKNOWN_BROWSER = translatable("Navegador")
UNKNOWN_SYSTEM = translatable("aparelho desconhecido")
DEVICE_LABEL_SEPARATOR = " no "
BROWSERS = (
    ("Edg", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser", "Samsung Internet"),
    ("Firefox", "Firefox"),
    ("FxiOS", "Firefox"),
    ("Chrome", "Chrome"),
    ("CriOS", "Chrome"),
    ("Safari", "Safari"),
)
SYSTEMS = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Windows", "Windows"),
    ("Macintosh", "Mac"),
    ("CrOS", "Chromebook"),
    ("Linux", "Linux"),
)


def init_devices(app: Flask) -> None:
    app.register_blueprint(devices_bp)
    app.before_request(guard_device)


def guard_device() -> ResponseReturnValue | None:
    if request.endpoint in UNGUARDED_ENDPOINTS or not current_user.is_authenticated:
        return None

    if DEVICE_SESSION_KEY not in session:
        adopt_existing_session(current_user.id)
        return None

    device = find_device(current_user.id, current_device_id())

    if device is None:
        logout_user()
        session.clear()
        return redirect(url_for("auth.login", aparelho="removido"))

    touch_device(device)

    return None


def current_device_id() -> str | None:
    return session.get(DEVICE_SESSION_KEY)


def find_device(user_id: int, device_id: str | None) -> AccountDevice | None:
    return AccountDevice.query.filter_by(id=device_id, user_id=user_id).first()


def list_devices(user_id: int) -> list[AccountDevice]:
    return (
        AccountDevice.query.filter_by(user_id=user_id)
        .order_by(AccountDevice.last_seen_at.desc(), AccountDevice.created_at.desc())
        .all()
    )


def adopt_existing_session(user_id: int) -> None:
    session_token = session.get(CSRF_SESSION_KEY)

    if session_token is None:
        register_current_device(user_id)
        return

    device_id = str(uuid5(NAMESPACE_URL, f"{user_id}:{session_token}"))
    register_current_device(user_id, device_id)


def register_current_device(user_id: int, device_id: str | None = None) -> None:
    now = utc_now()
    device_id = device_id or new_public_id()
    db.session.get(Usuario, user_id, with_for_update=True)

    if find_device(user_id, device_id) is not None:
        db.session.commit()
        session[DEVICE_SESSION_KEY] = device_id
        return

    for device in list_devices(user_id)[MAX_DEVICES - 1:]:
        db.session.delete(device)

    device = AccountDevice(
        id=device_id,
        user_id=user_id,
        label=describe_device(request.user_agent.string),
        created_at=now,
        last_seen_at=now,
    )
    db.session.add(device)
    db.session.commit()

    session[DEVICE_SESSION_KEY] = device_id


def forget_current_device() -> None:
    device_id = session.get(DEVICE_SESSION_KEY)

    if device_id is None:
        return

    ConversionJob.query.filter_by(device_id=device_id).update({"device_id": None})
    AccountDevice.query.filter_by(id=device_id).delete()
    db.session.commit()


def touch_device(device: AccountDevice, now: datetime | None = None) -> None:
    now = now or utc_now()

    if now - as_utc(device.last_seen_at) < LAST_SEEN_PRECISION:
        return

    AccountDevice.query.filter_by(id=device.id).update({"last_seen_at": now})
    db.session.commit()


def ensure_single_device_in_use(user: Usuario | None, now: datetime | None = None) -> None:
    if user is None or not is_pro_user(user):
        return

    if is_used_elsewhere(user.id, current_device_id(), now or utc_now()):
        raise UpgradeRequiredError(ACCOUNT_IN_USE_MESSAGE)


def is_used_elsewhere(user_id: int, device_id: str | None, now: datetime) -> bool:
    just_sent = ConversionJob.created_at > now - IN_USE_WINDOW
    still_running = db.and_(
        ConversionJob.status.in_(PENDING_STATUSES),
        ConversionJob.created_at > now - LONGEST_CONVERSION,
    )
    other_job = (
        db.session.query(ConversionJob.id)
        .filter(ConversionJob.user_id == user_id)
        .filter(ConversionJob.device_id.is_not(None), ConversionJob.device_id != device_id)
        .filter(db.or_(just_sent, still_running))
        .first()
    )

    return other_job is not None


def describe_device(user_agent: str) -> str:
    browser = first_match(user_agent, BROWSERS, UNKNOWN_BROWSER)
    system = first_match(user_agent, SYSTEMS, UNKNOWN_SYSTEM)

    return f"{browser}{DEVICE_LABEL_SEPARATOR}{system}"


def localize_device_label(label: str) -> str:
    browser, separator, system = label.partition(DEVICE_LABEL_SEPARATOR)

    if not separator:
        return label

    return translate(
        "{browser} no {system}",
        browser=translate(browser),
        system=translate(system),
    )


def first_match(text: str, names: tuple[tuple[str, str], ...], default: str) -> str:
    return next((name for marker, name in names if marker in text), default)


@devices_bp.post("/conta/aparelhos/<device_id>/sair")
@login_required
def sign_out_device(device_id: str) -> ResponseReturnValue:
    AccountDevice.query.filter_by(id=device_id, user_id=current_user.id).delete()
    db.session.commit()

    return redirect(url_for("home.conta"))
