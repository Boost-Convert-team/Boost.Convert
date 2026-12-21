from Blueprints.services.convertions_services.documents.tabular_data import read_excel_preserving_values


def convert_excel_csv(input_path, output_path):
    read_excel_preserving_values(input_path).to_csv(output_path, index=False)
