from Blueprints.services.convertions_services.documents.spreadsheet_writer import write_workbook
from Blueprints.services.convertions_services.documents.tabular_data import SheetTable, read_csv_table


def convert_csv_xlsx(input_path, output_path):
    write_workbook(output_path, [SheetTable("Planilha1", read_csv_table(input_path))])
