from Blueprints.services.convertions_services.documents.tabular_data import read_excel_preserving_values


def convert_excel_json(input_path, output_path):
    json_text = read_excel_preserving_values(input_path).to_json(
        orient="records",
        force_ascii=False,
        indent=2,
        date_format="iso",
    )

    with open(output_path, "w", encoding="utf-8") as file:
        file.write(json_text)
