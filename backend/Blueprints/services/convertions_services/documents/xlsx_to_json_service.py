import json
from collections.abc import Sequence

from Blueprints.services.convertions_services.documents.spreadsheet_formats import is_blank, to_data_value
from Blueprints.services.convertions_services.documents.spreadsheet_reader import read_workbook_tables


def convert_excel_json(input_path, output_path):
    tables = read_workbook_tables(input_path, to_data_value)
    records = {table.name: to_records(table.rows) for table in tables}
    content = records if len(tables) > 1 else records[tables[0].name]

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(content, file, ensure_ascii=False, indent=2)


def to_records(rows: Sequence[Sequence[object]]) -> list[dict[str, object]]:
    header, *body = rows
    names = get_unique_names(header)

    return [
        dict(zip(names, row))
        for row in body
        if not all(is_blank(value) for value in row)
    ]


def get_unique_names(header: Sequence[object]) -> list[str]:
    names: list[str] = []

    for index, value in enumerate(header, start=1):
        base_name = f"coluna_{index}" if is_blank(value) else str(value)
        name = base_name
        number = 1

        while name in names:
            name = f"{base_name}.{number}"
            number += 1

        names.append(name)

    return names
