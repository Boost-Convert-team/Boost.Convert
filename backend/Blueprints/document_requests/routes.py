from urllib.parse import quote

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user, login_required

from Blueprints.auth.account_email import build_documents_received_email, send_in_background
from Blueprints.billing.routes import BILLING_FLASH
from Blueprints.document_requests.errors import DocumentRequestError
from Blueprints.document_requests.limits import (
    DEFAULT_VALIDITY_DAYS,
    MAX_FILE_MB,
    MAX_FILES_PER_ITEM,
    MAX_ITEMS,
    MAX_MESSAGE_LENGTH,
    MAX_TITLE_LENGTH,
    VALIDITY_DAYS,
)
from Blueprints.document_requests.request_download import start_download
from Blueprints.document_requests.request_files import delete_request, find_item, receive_files, remove_file
from Blueprints.document_requests.request_service import (
    PRO_ONLY_MESSAGE,
    count_received_items,
    create_request,
    find_owned_request,
    find_public_request,
    finish_request,
    list_requests,
    reopen_request,
)
from Blueprints.main.seo_helpers import public_url
from Blueprints.services.access.access_service import UpgradeRequiredError, brazil_date_label, is_pro_user
from Blueprints.services.convertions_services.upload_flow.request_context import get_uploaded_files
from extensions import db
from i18n.messages import translate, translate_message
from models import DocumentRequest

document_requests_bp = Blueprint("document_requests", __name__)

BYTES_PER_KB = 1024
WHATSAPP_SHARE_URL = "https://wa.me/?text="


@document_requests_bp.get("/pedidos")
@login_required
def overview() -> ResponseReturnValue:
    return render_overview()


def render_overview(error_message: str | None = None) -> ResponseReturnValue:
    requests = list_requests(current_user)
    can_create = is_pro_user(current_user)

    if not can_create and not requests:
        return redirect_to_plans(PRO_ONLY_MESSAGE)

    page = render_template(
        "pedidos.html",
        requests=requests,
        can_create=can_create,
        error_message=error_message,
        form=request.form,
        validity_days=VALIDITY_DAYS,
        default_validity=DEFAULT_VALIDITY_DAYS,
        max_title_length=MAX_TITLE_LENGTH,
        max_message_length=MAX_MESSAGE_LENGTH,
        max_items=MAX_ITEMS,
        count_received=count_received_items,
        date_label=brazil_date_label,
    )

    return page, 400 if error_message else 200


@document_requests_bp.post("/pedidos")
@login_required
def create() -> ResponseReturnValue:
    try:
        document_request = create_request(current_user, request.form)
    except UpgradeRequiredError as error:
        return redirect_to_plans(str(error))
    except DocumentRequestError as error:
        db.session.rollback()
        return render_overview(error.message)

    return redirect_to_request(document_request.id)


@document_requests_bp.get("/pedidos/<request_id>")
@login_required
def details(request_id: str) -> ResponseReturnValue:
    document_request = get_owned_request_or_404(request_id)
    link = get_public_link(document_request)

    return render_template(
        "pedido.html",
        document_request=document_request,
        link=link,
        whatsapp_url=get_whatsapp_url(document_request, link),
        received=count_received_items(document_request),
        expires_label=brazil_date_label(document_request.expires_at),
        size_label=format_size,
    )


@document_requests_bp.post("/pedidos/<request_id>/baixar")
@login_required
def download(request_id: str) -> ResponseReturnValue:
    document_request = get_owned_request_or_404(request_id)

    try:
        job_id = start_download(current_user, document_request)
    except (ValueError, UpgradeRequiredError) as error:
        return flash_on_request_page(request_id, str(error))

    return redirect(url_for("home.conversion_status", job_id=job_id))


@document_requests_bp.post("/pedidos/<request_id>/reabrir")
@login_required
def reopen(request_id: str) -> ResponseReturnValue:
    reopen_request(get_owned_request_or_404(request_id))

    return flash_on_request_page(request_id, "Pedido reaberto. O mesmo link voltou a receber arquivos.")


@document_requests_bp.post("/pedidos/<request_id>/apagar")
@login_required
def delete(request_id: str) -> ResponseReturnValue:
    delete_request(current_app, get_owned_request_or_404(request_id))
    flash("Pedido e arquivos apagados.", BILLING_FLASH)

    return redirect(url_for("document_requests.overview" if is_pro_user(current_user) else "home.conta"))


@document_requests_bp.get("/enviar/<token>")
def send_page(token: str) -> ResponseReturnValue:
    document_request = find_public_request(token)

    if document_request is None:
        return render_closed_link()

    return render_template(
        "enviar_documentos.html",
        document_request=document_request,
        missing=len(document_request.items) - count_received_items(document_request),
        expires_label=brazil_date_label(document_request.expires_at),
        max_file_mb=MAX_FILE_MB,
        max_files=MAX_FILES_PER_ITEM,
        size_label=format_size,
    )


@document_requests_bp.post("/enviar/<token>/documentos/<item_id>")
def receive(token: str, item_id: str) -> ResponseReturnValue:
    document_request = find_public_request(token)
    item = find_item(document_request, item_id) if document_request else None

    if item is None:
        return render_closed_link()

    try:
        receive_files(document_request, item, get_uploaded_files())
    except DocumentRequestError as error:
        return answer_sender(token, item_id, error.message)

    return answer_sender(token, item_id)


@document_requests_bp.post("/enviar/<token>/arquivos/<file_id>/remover")
def remove(token: str, file_id: str) -> ResponseReturnValue:
    document_request = find_public_request(token)

    if document_request is None:
        return render_closed_link()

    try:
        remove_file(document_request, file_id)
    except DocumentRequestError as error:
        return answer_sender(token, None, error.message)

    return answer_sender(token)


@document_requests_bp.post("/enviar/<token>/terminar")
def finish(token: str) -> ResponseReturnValue:
    document_request = find_public_request(token)

    if document_request is None:
        return render_closed_link()

    try:
        finish_request(document_request)
    except DocumentRequestError as error:
        return answer_sender(token, None, error.message)

    notify_owner(document_request)

    return answer_sender(token)


def notify_owner(document_request: DocumentRequest) -> None:
    settings = current_app.config["MAIL"]

    if not settings.enabled:
        return

    send_in_background(
        settings,
        build_documents_received_email(
            settings,
            recipient=document_request.user.email,
            title=document_request.title,
            link=public_url(url_for("document_requests.details", request_id=document_request.id)),
        ),
    )


def answer_sender(
    token: str,
    item_id: str | None = None,
    error_message: str | None = None,
) -> ResponseReturnValue:
    if wants_json():
        return jsonify({"error": translate_message(error_message or "")}), 400 if error_message else 200

    if error_message:
        flash(error_message, BILLING_FLASH)

    return redirect(
        url_for(
            "document_requests.send_page",
            token=token,
            _anchor=f"documento-{item_id}" if item_id and not error_message else None,
        )
    )


def wants_json() -> bool:
    return request.accept_mimetypes.best_match(["text/html", "application/json"]) == "application/json"


def render_closed_link() -> ResponseReturnValue:
    return render_template("enviar_documentos.html", document_request=None), 404


def get_owned_request_or_404(request_id: str) -> DocumentRequest:
    document_request = find_owned_request(current_user, request_id)

    if document_request is None:
        abort(404)

    return document_request


def get_public_link(document_request: DocumentRequest) -> str:
    return public_url(url_for("document_requests.send_page", token=document_request.token))


def get_whatsapp_url(document_request: DocumentRequest, link: str) -> str:
    text = translate(
        "Olá! Preciso destes documentos: {title}. Envie as fotos por este link: {link}",
        title=document_request.title,
        link=link,
    )

    return f"{WHATSAPP_SHARE_URL}{quote(text)}"


def format_size(size_bytes: int) -> str:
    kilobytes = max(1, round(size_bytes / BYTES_PER_KB))

    if kilobytes < BYTES_PER_KB:
        return f"{kilobytes} KB"

    return translate_message(f"{kilobytes / BYTES_PER_KB:.1f} MB".replace(".", ","))


def redirect_to_plans(message: str) -> ResponseReturnValue:
    flash(message, "plan_limit")

    return redirect(url_for("main.planos"))


def redirect_to_request(request_id: str) -> ResponseReturnValue:
    return redirect(url_for("document_requests.details", request_id=request_id))


def flash_on_request_page(request_id: str, message: str) -> ResponseReturnValue:
    flash(message, BILLING_FLASH)

    return redirect_to_request(request_id)
