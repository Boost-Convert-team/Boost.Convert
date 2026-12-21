from docx import Document

from Blueprints.services.convertions_services.documents.tabular_data import (
    read_excel_preserving_values,
    to_display_text,
)


def convert_excel_docx(input_path, output_path):
    data_frame = read_excel_preserving_values(input_path)
    document = Document()
    table = document.add_table(rows=1, cols=len(data_frame.columns))

    for index, column in enumerate(data_frame.columns):
        table.rows[0].cells[index].text = to_display_text(column)

    for row in data_frame.itertuples(index=False):
        cells = table.add_row().cells
        for index, value in enumerate(row):
            cells[index].text = to_display_text(value)

    document.save(output_path)
