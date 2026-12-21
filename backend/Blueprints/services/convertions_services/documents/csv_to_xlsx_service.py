from Blueprints.services.convertions_services.documents.tabular_data import (
    read_csv_preserving_text,
    to_spreadsheet_values,
)


def convert_csv_xlsx(input_path, output_path):
    data_frame = to_spreadsheet_values(read_csv_preserving_text(input_path))
    data_frame.to_excel(output_path, index=False)
