from PIL import Image

from Blueprints.services.convertions_services.images.image_preservation import register_heif_support


def convert_heic_png(input_path, output_path, options=None):
    register_heif_support()

    with Image.open(input_path) as image:
        image.save(output_path, "PNG")
