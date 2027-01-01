import threading
from datetime import datetime, timedelta

from flask import Flask

from extensions import db
from models import utc_now
from Blueprints.document_requests.request_files import clean_expired_document_requests
from Blueprints.services.access.access_service import forget_expired_networks
from Blueprints.services.convertions_services.documents.libreoffice_service import warm_up_office
from Blueprints.services.convertions_services.runtime.isolated_conversion import (
    warm_up_conversion_processes,
)
from Blueprints.services.convertions_services.runtime.job_queue import (
    is_isolation_enabled,
    remove_abandoned_temp_dirs,
)
from Blueprints.services.convertions_services.runtime.job_recovery import recover_pending_jobs
from Blueprints.services.privacy.file_retention import (
    cleanup_expired_conversion_files,
    get_cleanup_interval_minutes,
    get_conversion_retention_minutes,
)

SECONDS_PER_MINUTE = 60

_last_cleanup_at: datetime | None = None
_cleanup_lock = threading.Lock()
_cleanup_thread: threading.Thread | None = None


def ensure_cleanup_running(app: Flask) -> None:
    global _cleanup_thread

    if app.testing:
        run_conversion_file_cleanup(app)
        return

    if _cleanup_thread is not None and _cleanup_thread.is_alive():
        return

    with _cleanup_lock:
        if _cleanup_thread is not None and _cleanup_thread.is_alive():
            return

        _cleanup_thread = threading.Thread(
            target=clean_periodically,
            args=(app, threading.Event()),
            name="limpeza-de-arquivos",
            daemon=True,
        )
        _cleanup_thread.start()


def clean_periodically(app: Flask, stop: threading.Event) -> None:
    warm_up_quietly(app)

    while not stop.is_set():
        with app.app_context():
            clean_conversion_files(app)

        stop.wait(get_cleanup_interval_minutes(app) * SECONDS_PER_MINUTE)


def warm_up_quietly(app: Flask) -> None:
    if not is_isolation_enabled(app):
        return

    try:
        warm_up_conversion_processes()
    except Exception as error:
        app.logger.error("Processo de conversao nao pre-carregado: %s", type(error).__name__)

    try:
        warm_up_office()
    except Exception as error:
        app.logger.error("LibreOffice nao pre-carregado: %s", type(error).__name__)


def run_conversion_file_cleanup(app: Flask) -> None:
    if not is_cleanup_due(app):
        return

    clean_conversion_files(app)


def is_cleanup_due(app: Flask) -> bool:
    global _last_cleanup_at

    now = utc_now()
    interval = timedelta(minutes=get_cleanup_interval_minutes(app))

    with _cleanup_lock:
        if _last_cleanup_at is not None and now < _last_cleanup_at + interval:
            return False

        _last_cleanup_at = now

    return True


def clean_conversion_files(app: Flask) -> None:
    cleaners = (
        recover_pending_jobs,
        cleanup_expired_conversion_files,
        clean_temp_dirs,
        clean_expired_networks,
        clean_expired_document_requests,
    )

    for clean in cleaners:
        try:
            clean(app)
        except Exception as error:
            db.session.rollback()
            app.logger.error(
                "Erro ao limpar arquivos temporarios de conversao (%s): %s",
                clean.__name__,
                type(error).__name__,
            )


def clean_temp_dirs(app: Flask) -> None:
    cutoff = utc_now() - timedelta(minutes=get_conversion_retention_minutes(app))
    remove_abandoned_temp_dirs(cutoff.timestamp())


def clean_expired_networks(app: Flask) -> None:
    forget_expired_networks()
