from flask import current_app, flash, redirect, url_for
from extensions import db
from Blueprints.auth.devices import current_device_id, ensure_single_device_in_use
from Blueprints.handlers.conversion_error_pages import render_conversion_error_response
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import (
    get_plan_name,
    validate_multi_file_count,
)
from Blueprints.services.convertions_services.upload_flow.job_factory import create_file_collection_job, create_pdf_collection_job, create_single_conversion_job, discard_job_files
from Blueprints.services.convertions_services.upload_flow.job_submission import submit_jobs
from Blueprints.services.convertions_services.upload_flow.request_context import get_conversion_request_context, get_uploaded_files
from Blueprints.services.privacy.audit import create_conversion_audit
from Blueprints.services.access.access_service import UpgradeRequiredError, is_pro_user, reserve_tool_usage


PRO_ONLY_TOOL_MESSAGE = "Esta ferramenta é exclusiva do plano PRO. Assine o PRO para usar."

def handle_conversion(allowed_extension, convert_function, output_extension, tool_name, extra_options=None):
    try:
        context = get_conversion_request_context()
        context.options.update(extra_options or {})
        files = get_valid_upload_files()
        validate_uploaded_file_count(files, context.usuario, tool_name)
        reserve_usage(context, amount=len(files))
        
        jobs = create_single_conversion_jobs(
            files,
            context,
            allowed_extension,
            output_extension,
            tool_name,
        )

        return save_submit_and_redirect(jobs, convert_function)
    except Exception as exc:
        return handle_conversion_error(exc, "Arquivo recusado: %s", "Erro ao criar jobs de conversao")


def create_single_conversion_jobs(files, context, allowed_extensions, output_extension, tool_name):
    jobs = []

    try:
        for file in files:
            jobs.append(
                create_single_conversion_job(
                    file=file,
                    usuario=context.usuario,
                    session_id=context.session_id,
                    allowed_extensions=allowed_extensions,
                    output_extension=output_extension,
                    tool_name=tool_name,
                    options=context.options,
                )
            )
    except Exception:
        discard_job_files(jobs)
        raise

    return jobs


def handle_pdf_collection_conversion(convert_function, output_extension, tool_name):
    try:
        context = get_conversion_request_context()
        files = get_valid_upload_files()

        if len(files) < 2:
            return render_conversion_error_response(ValueError("Envie pelo menos dois arquivos PDF."), 400)

        validate_uploaded_file_count(files, context.usuario, tool_name)
        reserve_usage(context, amount=1)

        job = create_pdf_collection_job(
            files=files,
            usuario=context.usuario,
            session_id=context.session_id,
            output_extension=output_extension,
            tool_name=tool_name,
            options=context.options,
        )
        save_and_submit_jobs([job], convert_function)
        return redirect(url_for("home.conversion_status", job_id=job.id))
    
    except Exception as exc:
        return handle_conversion_error(exc, "Colecao PDF recusada: %s", "Erro ao criar job de colecao PDF")


def handle_file_collection_conversion(
    allowed_extensions,
    convert_function,
    output_extension,
    tool_name,
    original_label=None,
    build_plan_options=None,
    count_files=len,
):
    try:
        context = get_conversion_request_context()

        if build_plan_options is not None:
            context.options.update(build_plan_options(get_plan_name(context.usuario)))

        files = get_valid_upload_files()

        if len(files) < 1:
            return render_conversion_error_response(ValueError("Envie pelo menos um arquivo."), 400)

        validate_uploaded_file_count(files, context.usuario, tool_name, count_files)
        reserve_usage(context, amount=1)

        job = create_file_collection_job(
            files=files,
            usuario=context.usuario,
            session_id=context.session_id,
            allowed_extensions=allowed_extensions,
            output_extension=output_extension,
            tool_name=tool_name,
            original_label=original_label,
            options=context.options,
        )
        save_and_submit_jobs([job], convert_function)
        return redirect(url_for("home.conversion_status", job_id=job.id))
    
    except Exception as exc:
        return handle_conversion_error(exc, "Colecao de arquivos recusada: %s", "Erro ao criar job de colecao de arquivos")

def handle_pro_only_refusal(tool_name):
    return handle_conversion_error(
        UpgradeRequiredError(PRO_ONLY_TOOL_MESSAGE),
        f"Ferramenta PRO recusada ({tool_name}): %s",
        "Erro ao recusar ferramenta PRO",
    )

def get_valid_upload_files():
    files = get_uploaded_files()

    if not files: raise ValueError("Nenhum arquivo enviado")

    return files

def validate_uploaded_file_count(files, usuario, tool_name, count_files=len):
    count_valid, count_message = validate_multi_file_count(count_files(files), usuario, tool_name)

    if count_valid: return
    if not is_pro_user(usuario): raise UpgradeRequiredError(count_message)

    raise ValueError(count_message)

def reserve_usage(context, amount):
    ensure_single_device_in_use(context.usuario)
    reserve_tool_usage(
        usuario=context.usuario,
        session_id=context.session_id,
        amount=amount,
        network_key=context.network_key,
    )

def save_submit_and_redirect(jobs, convert_function):
    job_ids = save_and_submit_jobs(jobs, convert_function)

    return redirect_to_job_status(job_ids)

def save_and_submit_jobs(jobs, convert_function):
    runtime_options_by_job_id = {job.id: getattr(job, "runtime_options", job.options or {}) for job in jobs}
    job_ids = save_jobs(jobs)
    submit_jobs(job_ids, convert_function, runtime_options_by_job_id)

    return job_ids

def save_jobs(jobs):
    job_ids = [job.id for job in jobs]

    for job in jobs:
        job.device_id = current_device_id()
        db.session.add(job)
        create_conversion_audit(job)

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        discard_job_files(jobs)
        raise

    return job_ids

def redirect_to_job_status(job_ids):
    if len(job_ids) == 1: return redirect(url_for("home.conversion_status", job_id=job_ids[0]))

    return redirect(url_for("home.conversion_batch_status", job_ids=",".join(job_ids)))

def handle_conversion_error(exc, refused_log_message, internal_log_message):
    db.session.rollback()

    if isinstance(exc, UpgradeRequiredError):
        current_app.logger.info(refused_log_message, type(exc).__name__)
        flash(str(exc), "plan_limit")
        return redirect(url_for("main.planos"))

    if isinstance(exc, PermissionError):
        current_app.logger.info(refused_log_message, type(exc).__name__)
        return render_conversion_error_response(exc, 403)

    if isinstance(exc, ValueError):
        current_app.logger.info(refused_log_message, type(exc).__name__)
        return render_conversion_error_response(exc, 400)
    
    current_app.logger.exception("%s: %s", internal_log_message, type(exc).__name__)

    return render_conversion_error_response(RuntimeError("Erro ao processar os arquivos."), 500)
