from Blueprints.services.convertions_services.images.images_to_pdf_service import save_images_as_pdf


def convert_jpg_pdf(input_path, output_path):
    save_images_as_pdf([input_path], output_path)
