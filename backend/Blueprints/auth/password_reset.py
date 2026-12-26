from datetime import timedelta

from flask import Blueprint, abort, current_app, flash, render_template, request
from flask.typing import ResponseReturnValue
from itsdangerous import BadSignature, URLSafeTimedSerializer

from Blueprints.auth.account_email import build_password_reset_email, send_in_background
from Blueprints.auth.authentication import (
    EMAIL_FIELD,
    MIN_PASSWORD_LENGTH,
    PASSWORD_FIELD,
    flash_and_redirect,
    normalize_email,
)
from Blueprints.auth.passwords import hash_password
from Blueprints.auth.session_guard import credential_fingerprint, matches_credential
from Blueprints.main.seo_helpers import public_url
from extensions import db
from models import Usuario

password_reset_bp = Blueprint("password_reset", __name__)

TOKEN_FIELD = "token"
TOKEN_SALT = "password-reset"
TOKEN_LIFETIME = timedelta(minutes=30)
REQUEST_RECEIVED_MESSAGE = (
    "Se este e-mail tiver uma conta, o link chega em alguns minutos. Confira também o spam."
)
INVALID_LINK_MESSAGE = "Este link venceu ou já foi usado. Peça um novo."
PASSWORD_CHANGED_MESSAGE = "Senha alterada. Pode entrar."
SHORT_PASSWORD_MESSAGE = f"A senha precisa ter pelo menos {MIN_PASSWORD_LENGTH} caracteres."


@password_reset_bp.before_request
def require_mail() -> None:
    if not current_app.config["MAIL"].enabled:
        abort(404)


@password_reset_bp.route("/esqueci-senha", methods=["GET", "POST"])
def request_link() -> ResponseReturnValue:
    if request.method == "GET":
        return render_template("esqueci_senha.html")

    email = normalize_email(request.form.get(EMAIL_FIELD))
    user = Usuario.query.filter_by(email=email).first()

    if user is not None:
        send_reset_link(user)

    return flash_and_redirect(REQUEST_RECEIVED_MESSAGE, "password_reset.request_link")


@password_reset_bp.route("/redefinir-senha", methods=["GET", "POST"])
def choose_password() -> ResponseReturnValue:
    if request.method == "GET":
        return render_template("redefinir_senha.html", token="")

    token = request.form.get(TOKEN_FIELD, "")
    password = request.form.get(PASSWORD_FIELD, "")
    user = find_user_by_token(token)

    if user is None:
        return flash_and_redirect(INVALID_LINK_MESSAGE, "password_reset.request_link")

    if len(password) < MIN_PASSWORD_LENGTH:
        flash(SHORT_PASSWORD_MESSAGE)
        return render_template("redefinir_senha.html", token=token)

    user.senha = hash_password(password)
    db.session.commit()

    return flash_and_redirect(PASSWORD_CHANGED_MESSAGE, "auth.login")


def send_reset_link(user: Usuario) -> None:
    settings = current_app.config["MAIL"]
    message = build_password_reset_email(
        settings,
        recipient=user.email,
        link=f"{public_url('/redefinir-senha')}#{create_token(user)}",
        minutes=int(TOKEN_LIFETIME.total_seconds() // 60),
    )

    send_in_background(settings, message)


def create_token(user: Usuario) -> str:
    return token_serializer().dumps([user.id, credential_fingerprint(user)])


def find_user_by_token(token: str) -> Usuario | None:
    try:
        user_id, fingerprint = token_serializer().loads(
            token,
            max_age=int(TOKEN_LIFETIME.total_seconds()),
        )
    except BadSignature:
        return None

    user = db.session.get(Usuario, user_id)

    if user is None or not matches_credential(user, fingerprint):
        return None

    return user


def token_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.secret_key, salt=TOKEN_SALT)
