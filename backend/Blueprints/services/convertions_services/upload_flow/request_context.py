from dataclasses import dataclass
from flask import request
from flask_login import current_user
from Blueprints.services.convertions_services.conversion_rules.conversion_options import (
    sanitize_conversion_options,
)
from Blueprints.services.access.network_identity import get_network_key
from Blueprints.services.access.session_service import get_anonymous_session_id

@dataclass
class ConversionRequestContext:
    usuario: object
    session_id: str | None
    network_key: str | None
    options: dict

def get_conversion_request_context():
    usuario = current_user if current_user.is_authenticated else None
    is_visitor = usuario is None

    return ConversionRequestContext(
        usuario=usuario,
        session_id=get_anonymous_session_id() if is_visitor else None,
        network_key=get_network_key() if is_visitor else None,
        options=sanitize_conversion_options(request.path, request.form),
    )

def get_uploaded_files():
    files = request.files.getlist("files") or request.files.getlist("file")
    return [file for file in files if file and file.filename]
