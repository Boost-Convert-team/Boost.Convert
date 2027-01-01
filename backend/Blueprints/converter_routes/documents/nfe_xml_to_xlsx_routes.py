from flask import Blueprint
from flask.typing import ResponseReturnValue

from Blueprints.handlers.conversion_handlers import handle_file_collection_conversion
from Blueprints.services.convertions_services.documents.nfe_xml_to_xlsx_service import (
    convert_nfe_xml_xlsx,
    count_xml_files,
)
from i18n.markers import translatable

nfe_xml_xlsx_bp = Blueprint("nfe_xml_to_xlsx", __name__, url_prefix="/convert")


@nfe_xml_xlsx_bp.post("/nfe-xml-to-xlsx")
def nfe_xml_to_xlsx() -> ResponseReturnValue:
    return handle_file_collection_conversion(
        allowed_extensions=("xml", "zip"),
        convert_function=convert_nfe_xml_xlsx,
        output_extension="xlsx",
        tool_name="nfe_xml_to_xlsx",
        original_label=translatable("Notas fiscais"),
        count_files=count_xml_files,
    )
