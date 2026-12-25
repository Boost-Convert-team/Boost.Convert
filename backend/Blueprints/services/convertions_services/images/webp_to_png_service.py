from Blueprints.services.convertions_services.images.image_preservation import convert_image_to_png


def convert_webp_png(input_path, output_path, options=None):
    convert_image_to_png(input_path, output_path)
