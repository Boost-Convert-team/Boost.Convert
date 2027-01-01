from functools import lru_cache
from typing import Callable

from Blueprints.converter_routes.registry import SIMPLE_CONVERTER_ROUTES
from Blueprints.services.convertions_services.documents.court_filing_service import convert_court_filing
from Blueprints.services.convertions_services.documents.files_to_zip_service import convert_files_zip
from Blueprints.services.convertions_services.documents.nfe_xml_to_xlsx_service import convert_nfe_xml_xlsx
from Blueprints.services.convertions_services.documents.pdf_merge_service import convert_pdf_merge
from Blueprints.services.convertions_services.documents.requested_documents_service import convert_requested_documents
from Blueprints.services.convertions_services.documents.saved_routine_service import convert_saved_routine
from Blueprints.services.convertions_services.images.images_to_pdf_service import convert_images_pdf

COLLECTION_CONVERTERS = {
    "files_to_zip": convert_files_zip,
    "images_to_pdf": convert_images_pdf,
    "nfe_xml_to_xlsx": convert_nfe_xml_xlsx,
    "pdf_court_filing": convert_court_filing,
    "pdf_merge": convert_pdf_merge,
    "requested_documents": convert_requested_documents,
    "saved_routine": convert_saved_routine,
}


@lru_cache(maxsize=1)
def converters_by_tool() -> dict[str, Callable]:
    catalog = {route.tool_name: route.convert_function for route in SIMPLE_CONVERTER_ROUTES}
    catalog.update(COLLECTION_CONVERTERS)

    return catalog


def find_converter(tool_name: str) -> Callable | None:
    return converters_by_tool().get(tool_name)
