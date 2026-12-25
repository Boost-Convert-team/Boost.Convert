from Blueprints.services.convertions_services.images.svg_rendering import render_svg_png


def convert_svg_png(input_path, output_path):
    with open(output_path, "wb") as file:
        file.write(render_svg_png(input_path))
