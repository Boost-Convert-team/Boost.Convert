from flask import request


UPLOAD_HEADER = "X-Boost-Upload"


def is_upload_request() -> bool:
    """O envio com progresso segue o redirecionamento sozinho; a página é aberta depois."""

    return UPLOAD_HEADER in request.headers
