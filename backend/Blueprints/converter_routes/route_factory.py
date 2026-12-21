from flask import Blueprint
from flask.typing import ResponseReturnValue
from flask_login import current_user

from Blueprints.converter_routes.registry.models import SimpleConverterRoute
from Blueprints.handlers.conversion_error_pages import render_conversion_error_response
from Blueprints.handlers.conversion_handlers import handle_conversion, handle_pro_only_refusal
from Blueprints.services.access.access_service import is_pro_user
from Blueprints.services.convertions_services.upload_flow.request_context import get_uploaded_files


MIXED_FORMATS_MESSAGE = "Envie arquivos do mesmo formato nesta ferramenta."


def create_simple_converter_blueprint(route: SimpleConverterRoute) -> Blueprint:
    blueprint = Blueprint(route.blueprint_name, __name__)
    blueprint.add_url_rule(
        route.url_rule,
        endpoint=route.endpoint,
        view_func=create_simple_converter_view(route),
        methods=["POST"],
    )

    return blueprint


def create_simple_converter_view(route: SimpleConverterRoute):
    def converter_view() -> ResponseReturnValue:
        if route.pro_only and not is_pro_user(get_current_user()):
            return handle_pro_only_refusal(route.tool_name)

        output_extension = resolve_output_extension(route)

        if output_extension is None:
            return render_conversion_error_response(ValueError(MIXED_FORMATS_MESSAGE), 400)

        return handle_conversion(
            allowed_extension=route.allowed_extensions,
            convert_function=route.convert_function,
            output_extension=output_extension,
            tool_name=route.tool_name,
        )

    converter_view.__name__ = route.endpoint

    return converter_view


def get_current_user():
    if current_user.is_authenticated:
        return current_user

    return None


def resolve_output_extension(route: SimpleConverterRoute) -> str | None:
    if route.output_extension is not None:
        return route.output_extension

    extensions = {get_file_extension(file.filename) for file in get_uploaded_files()}

    if len(extensions) > 1:
        return None

    return extensions.pop() if extensions else route.allowed_extensions[0]


def get_file_extension(filename: str) -> str:
    if "." not in filename:
        return ""

    return filename.rsplit(".", 1)[-1].lower()
