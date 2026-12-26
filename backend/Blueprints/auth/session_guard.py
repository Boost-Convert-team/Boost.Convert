import hashlib
import hmac

from flask import current_app, session

from extensions import db
from models import Usuario

CREDENTIAL_SESSION_KEY = "_credential"


def remember_credential(user: Usuario) -> None:
    session[CREDENTIAL_SESSION_KEY] = credential_fingerprint(user)


def load_session_user(user_id: str) -> Usuario | None:
    user = db.session.get(Usuario, int(user_id)) if user_id.isdigit() else None

    if user is None:
        return None

    remembered = session.get(CREDENTIAL_SESSION_KEY)

    if remembered is None:
        remember_credential(user)
        return user

    if not matches_credential(user, remembered):
        return None

    return user


def matches_credential(user: Usuario, fingerprint: object) -> bool:
    return hmac.compare_digest(str(fingerprint), credential_fingerprint(user))


def credential_fingerprint(user: Usuario) -> str:
    return hmac.new(
        str(current_app.secret_key).encode("utf-8"),
        f"{user.id}:{user.senha or ''}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:32]
