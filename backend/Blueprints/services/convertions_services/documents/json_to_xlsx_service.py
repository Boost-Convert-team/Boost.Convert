from Blueprints.services.convertions_services.documents.json_tables import build_json_sheets, read_json_content
from Blueprints.services.convertions_services.documents.spreadsheet_writer import write_workbook


def convert_json_xlsx(input_path, output_path):
    write_workbook(output_path, build_json_sheets(read_json_content(input_path)))
