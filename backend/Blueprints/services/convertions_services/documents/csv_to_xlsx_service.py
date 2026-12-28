from Blueprints.services.convertions_services.documents.spreadsheet_writer import write_workbook
from Blueprints.services.convertions_services.documents.tabular_data import SheetTable, read_csv_table
from Blueprints.services.convertions_services.naming.output_names import read_name_words


def convert_csv_xlsx(input_path, output_path, options=None):
    sheet_name = f"{read_name_words(options).sheet}1"
    write_workbook(output_path, [SheetTable(sheet_name, read_csv_table(input_path))])
