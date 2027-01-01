import secrets
from datetime import datetime, time, timedelta
from typing import Mapping

from sqlalchemy import func

from Blueprints.document_requests.errors import DocumentRequestError
from Blueprints.document_requests.limits import (
    DEFAULT_VALIDITY_DAYS,
    MAX_ACTIVE_REQUESTS,
    MAX_ITEMS,
    MAX_LABEL_LENGTH,
    MAX_MESSAGE_LENGTH,
    MAX_TITLE_LENGTH,
    VALIDITY_DAYS,
)
from Blueprints.services.access.access_service import (
    BRAZIL_TIME,
    UpgradeRequiredError,
    is_pro_user,
    lock_usage_key,
    utc_now,
)
from extensions import db
from models import DocumentRequest, DocumentRequestFile, DocumentRequestItem, Usuario

TOKEN_BYTES = 24
PRO_ONLY_MESSAGE = "Pedir documentos por link é exclusivo do plano PRO. Assine o PRO para usar."
CLOSED_MESSAGE = "Este pedido já foi encerrado. Fale com quem pediu os documentos."


def create_request(
    owner: Usuario,
    form: Mapping[str, str],
    now: datetime | None = None,
) -> DocumentRequest:
    now = now or utc_now()
    ensure_can_create(owner)

    title = clean_line(form.get("title"))[:MAX_TITLE_LENGTH]
    labels = parse_labels(form.get("items", ""))

    if not title:
        raise DocumentRequestError("Dê um nome para o pedido.")

    lock_account(owner.id)
    ensure_room_for_request(owner.id, now)

    document_request = DocumentRequest(
        user_id=owner.id,
        token=secrets.token_urlsafe(TOKEN_BYTES),
        title=title,
        message=clean_message(form.get("message")),
        created_at=now,
        expires_at=get_expiry(read_validity_days(form.get("validity")), now),
        items=[DocumentRequestItem(label=label, position=position) for position, label in enumerate(labels, start=1)],
    )
    db.session.add(document_request)
    db.session.commit()

    return document_request


def ensure_can_create(owner: Usuario) -> None:
    if not is_pro_user(owner):
        raise UpgradeRequiredError(PRO_ONLY_MESSAGE)


def lock_account(user_id: int) -> None:
    lock_usage_key(f"document-requests:{user_id}")


def ensure_room_for_request(user_id: int, now: datetime) -> None:
    if active_requests(user_id, now).count() >= MAX_ACTIVE_REQUESTS:
        raise DocumentRequestError(
            f"Você já tem {MAX_ACTIVE_REQUESTS} pedidos abertos. Apague um pedido antigo para criar outro."
        )


def clean_line(text: str | None) -> str:
    return " ".join(str(text or "").replace("\x00", "").split())


def clean_message(text: str | None) -> str | None:
    lines = [clean_line(line) for line in str(text or "").splitlines()]

    return "\n".join(line for line in lines if line)[:MAX_MESSAGE_LENGTH] or None


def parse_labels(text: str) -> list[str]:
    lines = [clean_line(line)[:MAX_LABEL_LENGTH] for line in text.splitlines()]
    label_by_key: dict[str, str] = {}

    for line in filter(None, lines):
        label_by_key.setdefault(line.casefold(), line)

    labels = list(label_by_key.values())

    if not labels:
        raise DocumentRequestError("Escreva pelo menos um documento, um por linha.")

    if len(labels) > MAX_ITEMS:
        raise DocumentRequestError(f"Cada pedido aceita até {MAX_ITEMS} documentos.")

    return labels


def read_validity_days(value: str | None) -> int:
    days = int(value) if str(value or "").isdecimal() else DEFAULT_VALIDITY_DAYS

    return days if days in VALIDITY_DAYS else DEFAULT_VALIDITY_DAYS


def get_expiry(days: int, now: datetime) -> datetime:
    last_day = now.astimezone(BRAZIL_TIME).date() + timedelta(days=days)

    return datetime.combine(last_day, time(23, 59, 59), BRAZIL_TIME).astimezone(now.tzinfo)


def active_requests(user_id: int, now: datetime | None = None):
    return DocumentRequest.query.filter(
        DocumentRequest.user_id == user_id,
        DocumentRequest.expires_at > (now or utc_now()),
    )


def list_requests(owner: Usuario) -> list[DocumentRequest]:
    return active_requests(owner.id).order_by(DocumentRequest.created_at.desc()).all()


def find_owned_request(owner: Usuario, request_id: str) -> DocumentRequest | None:
    return active_requests(owner.id).filter(DocumentRequest.id == request_id).first()


def find_public_request(token: str) -> DocumentRequest | None:
    return DocumentRequest.query.filter(
        DocumentRequest.token == token,
        DocumentRequest.expires_at > utc_now(),
    ).first()


def count_received_items(document_request: DocumentRequest) -> int:
    return sum(1 for item in document_request.items if item.files)


def lock_open_request(document_request: DocumentRequest) -> DocumentRequest:
    request_id = document_request.id
    lock_account(document_request.user_id)
    current = DocumentRequest.query.filter_by(id=request_id).populate_existing().first()

    if current is None or current.submitted_at is not None:
        raise DocumentRequestError(CLOSED_MESSAGE)

    return current


def finish_request(document_request: DocumentRequest) -> None:
    current = lock_open_request(document_request)

    if count_request_files(current.id) == 0:
        raise DocumentRequestError("Envie pelo menos um documento antes de terminar.")

    current.submitted_at = utc_now()
    db.session.commit()


def reopen_request(document_request: DocumentRequest) -> None:
    document_request.submitted_at = None
    db.session.commit()


def count_request_files(request_id: str) -> int:
    return (
        db.session.query(func.count(DocumentRequestFile.id))
        .join(DocumentRequestItem)
        .filter(DocumentRequestItem.request_id == request_id)
        .scalar()
    )
