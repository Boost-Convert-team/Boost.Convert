from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import get_csv_separator
from Blueprints.services.convertions_services.documents.json_tables import build_json_table, read_json_content
from Blueprints.services.convertions_services.documents.tabular_data import write_csv


def convert_json_csv(input_path, output_path, options=None):
    table = build_json_table(read_json_content(input_path))

    write_csv(output_path, table.rows, get_csv_separator(options))
