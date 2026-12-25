from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_image_quality,
)
from Blueprints.services.convertions_services.images.image_preservation import convert_image_to_jpeg


def convert_webp_jpg(input_path, output_path, options=None):
    convert_image_to_jpeg(input_path, output_path, get_image_quality(options or {}))
