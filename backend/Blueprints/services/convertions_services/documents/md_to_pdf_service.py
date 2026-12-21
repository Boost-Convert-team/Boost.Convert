from Blueprints.services.convertions_services.documents.text_pdf import convert_text_file_to_pdf


def convert_markdown_pdf(input_path, output_path):
    convert_text_file_to_pdf(input_path, output_path)
