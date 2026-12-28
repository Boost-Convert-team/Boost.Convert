import re

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask.typing import ResponseReturnValue
from flask_login import login_user, logout_user
from sqlalchemy.exc import IntegrityError

from extensions import db, oauth
from models import Usuario
from Blueprints.auth.devices import DEVICE_REMOVED_MESSAGE, forget_current_device, register_current_device
from Blueprints.auth.passwords import hash_password, needs_password_rehash, spend_password_check_time, verify_password
from Blueprints.auth.session_guard import remember_credential


auth_bp = Blueprint("auth", __name__)

EMAIL_FIELD = "nomeForm"
PASSWORD_FIELD = "senhaForm"
INVALID_LOGIN_MESSAGE = "Usuário ou senha inválidos."
MAX_EMAIL_LENGTH = 200
MIN_PASSWORD_LENGTH = 8
EMAIL_PATTERN = re.compile(r"[^@\s\x00-\x1f]+@[^@\s\x00-\x1f]+\.[^@\s\x00-\x1f]+")
REGISTRATION_REFUSED_MESSAGE = "Não foi possível concluir o cadastro com estes dados."
GOOGLE_FAILED_MESSAGE = "Não foi possível entrar com o Google. Tente novamente."
PASSWORD_REPLACED_MESSAGE = "Sua conta agora entra pelo Google. A senha antiga foi desativada por segurança."
ACCOUNT_FLASH = "billing"
GOOGLE_PICTURE_PREFIX = "https://lh3.googleusercontent.com/"
PICTURE_URL_MAX_LENGTH = 500
PENDING_INVITE_KEY = "pending_team_invite"


def normalize_email(email: str | None) -> str:
    return (email or "").replace("\x00", "").strip().lower()


def get_auth_form_data() -> tuple[str, str]:
    email = normalize_email(request.form.get(EMAIL_FIELD))
    password = request.form.get(PASSWORD_FIELD, "")

    return email, password


def flash_and_redirect(message: str, endpoint: str) -> ResponseReturnValue:
    flash(message)

    return redirect(url_for(endpoint))


def get_registration_error(email: str, password: str) -> str | None:
    if not email or not password:
        return "Preencha email e senha para continuar."

    if len(email) > MAX_EMAIL_LENGTH or not EMAIL_PATTERN.fullmatch(email):
        return "Informe um email valido."

    if len(password) < MIN_PASSWORD_LENGTH:
        return f"A senha precisa ter pelo menos {MIN_PASSWORD_LENGTH} caracteres."

    return None


def start_authenticated_session(user: Usuario) -> None:
    pending_invite = session.get(PENDING_INVITE_KEY)
    forget_current_device()
    session.clear()
    session.permanent = True
    login_user(user)
    remember_credential(user)
    register_current_device(user.id)

    if pending_invite:
        session[PENDING_INVITE_KEY] = pending_invite


def redirect_after_login() -> ResponseReturnValue:
    pending_invite = session.get(PENDING_INVITE_KEY)

    if pending_invite:
        return redirect(url_for("teams.invitation", invite_id=pending_invite))

    return redirect(url_for("home.conta"))


def create_local_user(email: str, password: str) -> Usuario:
    user = Usuario(
        email=email,
        senha=hash_password(password),
    )
    db.session.add(user)
    db.session.commit()

    return user


def authenticate_local_user(email: str, password: str) -> Usuario | None:
    user = db.session.query(Usuario).filter_by(email=email).first()

    if user is None or not user.senha:
        spend_password_check_time(password)
        return None

    if not verify_password(user.senha, password):
        return None

    if needs_password_rehash(user.senha):
        user.senha = hash_password(password)
        db.session.commit()

    return user


def get_or_create_google_user(user_info: dict) -> Usuario | None:
    google_id = user_info.get("sub")
    email = normalize_email(user_info.get("email"))

    if not google_id or not email or user_info.get("email_verified") is not True:
        return None

    user = (
        Usuario.query.filter_by(google_id=google_id).first()
        or Usuario.query.filter_by(email=email).first()
    )

    if user is None:
        user = Usuario(email=email, google_id=google_id)
        db.session.add(user)

    if is_unproven_password_account(user):
        user.senha = None

    user.google_id = google_id
    user.nome = user.nome or user_info.get("name")
    user.picture_url = google_picture_url(user_info) or user.picture_url
    db.session.commit()

    return user


def has_unproven_password(user_info: dict) -> bool:
    user = Usuario.query.filter_by(email=normalize_email(user_info.get("email"))).first()

    return user is not None and is_unproven_password_account(user)


def is_unproven_password_account(user: Usuario) -> bool:
    return user.google_id is None and bool(user.senha)


def google_picture_url(user_info: dict) -> str | None:
    picture = user_info.get("picture")

    if not isinstance(picture, str) or len(picture) > PICTURE_URL_MAX_LENGTH:
        return None

    return picture if picture.startswith(GOOGLE_PICTURE_PREFIX) else None


def get_google_user_info(token: dict) -> dict:
    user_info = token.get("userinfo")

    if user_info:
        return user_info

    return oauth.google.userinfo()


@auth_bp.route("/registrar", methods=["GET", "POST"])
@auth_bp.route("/cadastro", methods=["GET", "POST"])
def registrar() -> ResponseReturnValue:
    if request.method == "GET":
        return render_template("registrar.html")

    email, password = get_auth_form_data()
    registration_error = get_registration_error(email, password)

    if registration_error:
        return flash_and_redirect(registration_error, "auth.registrar")

    if Usuario.query.filter_by(email=email).first():
        return flash_and_redirect(REGISTRATION_REFUSED_MESSAGE, "auth.registrar")

    try:
        user = create_local_user(email, password)
    except IntegrityError:
        db.session.rollback()
        return flash_and_redirect(REGISTRATION_REFUSED_MESSAGE, "auth.registrar")

    start_authenticated_session(user)

    return redirect_after_login()


@auth_bp.route("/login", methods=["GET", "POST"])
def login() -> ResponseReturnValue:
    if request.method == "GET":
        device_removed = request.args.get("aparelho") == "removido"
        notice = DEVICE_REMOVED_MESSAGE if device_removed else None
        return render_template("login.html", notice=notice)

    email, password = get_auth_form_data()

    if not email or not password:
        return flash_and_redirect(INVALID_LOGIN_MESSAGE, "auth.login")

    user = authenticate_local_user(email, password)

    if not user:
        return flash_and_redirect(INVALID_LOGIN_MESSAGE, "auth.login")

    start_authenticated_session(user)

    return redirect_after_login()


@auth_bp.route("/logout")
def logout() -> ResponseReturnValue:
    forget_current_device()
    logout_user()
    session.clear()

    return redirect(url_for("home.home"))


@auth_bp.route("/login/google")
def google_login() -> ResponseReturnValue:
    redirect_uri = current_app.config["GOOGLE_REDIRECT_URI"]

    try:
        return oauth.google.authorize_redirect(redirect_uri)
    except Exception as error:
        current_app.logger.warning("Falha ao iniciar o login Google: %s", type(error).__name__)
        return flash_and_redirect(GOOGLE_FAILED_MESSAGE, "auth.login")


@auth_bp.route("/login/google/callback")
def google_callback() -> ResponseReturnValue:
    try:
        user_info = get_google_user_info(oauth.google.authorize_access_token())
        replaces_password = has_unproven_password(user_info)
        user = get_or_create_google_user(user_info)
    except Exception as error:
        db.session.rollback()
        current_app.logger.warning("Falha no callback do login Google: %s", type(error).__name__)
        return flash_and_redirect(GOOGLE_FAILED_MESSAGE, "auth.login")

    if not user:
        return flash_and_redirect("Não foi possível entrar com o Google.", "auth.login")

    start_authenticated_session(user)

    if replaces_password:
        flash(PASSWORD_REPLACED_MESSAGE, ACCOUNT_FLASH)

    return redirect_after_login()
