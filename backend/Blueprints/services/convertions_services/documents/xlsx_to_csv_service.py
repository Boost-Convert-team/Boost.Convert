from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import get_csv_separator
from Blueprints.services.convertions_services.documents.spreadsheet_formats import to_data_value
from Blueprints.services.convertions_services.documents.spreadsheet_reader import read_workbook_tables
from Blueprints.services.convertions_services.documents.tabular_data import write_csv


def convert_excel_csv(input_path, output_path, options=None):
    table = read_workbook_tables(input_path, to_data_value)[0]

    write_csv(output_path, table.rows, get_csv_separator(options))
