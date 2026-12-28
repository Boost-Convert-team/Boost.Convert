from Blueprints.services.convertions_services.documents.json_tables import build_json_sheets, read_json_content
from Blueprints.services.convertions_services.documents.spreadsheet_writer import write_workbook
from Blueprints.services.convertions_services.naming.output_names import read_name_words


def convert_json_xlsx(input_path, output_path, options=None):
    sheet_name = f"{read_name_words(options).sheet}1"
    write_workbook(output_path, build_json_sheets(read_json_content(input_path), sheet_name))
