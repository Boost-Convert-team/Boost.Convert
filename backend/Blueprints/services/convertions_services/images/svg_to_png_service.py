import pymupdf


def convert_svg_png(input_path, output_path):
    with pymupdf.open(input_path) as document:
        document[0].get_pixmap(alpha=True).save(output_path)
