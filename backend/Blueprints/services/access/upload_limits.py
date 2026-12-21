from flask import Flask
from flask_login import current_user

from Blueprints.services.convertions_services.conversion_rules.conversion_limits import (
    BYTES_PER_MB,
    format_limit_mb,
    get_file_count_limits,
    get_tool_extensions,
    get_tool_name,
    get_upload_limit_mb,
)


def upload_limits_for(route: str) -> dict[str, object]:
    user = current_user if current_user.is_authenticated else None
    input_extension, output_extension = get_tool_extensions(route)
    limit_mb, _category, plan = get_upload_limit_mb(user, input_extension, output_extension)

    return {
        "plan": plan,
        "max_files": get_file_count_limits(get_tool_name(route))[plan],
        "max_bytes": limit_mb * BYTES_PER_MB,
        "max_size_label": format_limit_mb(limit_mb),
    }


def register_upload_limit_helpers(app: Flask) -> None:
    app.add_template_global(upload_limits_for)
