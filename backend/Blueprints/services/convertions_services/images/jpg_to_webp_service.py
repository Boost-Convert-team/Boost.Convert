from Blueprints.services.convertions_services.images.image_preservation import convert_image_to_webp


def convert_jpg_webp(input_path, output_path, options=None):
    convert_image_to_webp(input_path, output_path)
