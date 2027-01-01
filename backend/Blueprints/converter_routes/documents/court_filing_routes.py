from flask import Blueprint
from flask.typing import ResponseReturnValue

from Blueprints.handlers.conversion_handlers import handle_file_collection_conversion
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import COURT_SCANNED_PAGE_LIMITS
from Blueprints.services.convertions_services.documents.court_filing_service import convert_court_filing
from Blueprints.services.convertions_services.documents.pdf_preparation import PREPARABLE_EXTENSIONS
from i18n.markers import translatable

court_filing_bp = Blueprint("court_filing", __name__, url_prefix="/convert")


@court_filing_bp.post("/pdf-court-filing")
def court_filing() -> ResponseReturnValue:
    return handle_file_collection_conversion(
        allowed_extensions=PREPARABLE_EXTENSIONS,
        convert_function=convert_court_filing,
        output_extension="zip",
        tool_name="pdf_court_filing",
        original_label=translatable("Documentos para o tribunal"),
        build_plan_options=build_plan_options,
    )


def build_plan_options(plan: str) -> dict[str, int]:
    return {"scanned_page_limit": COURT_SCANNED_PAGE_LIMITS[plan]}
