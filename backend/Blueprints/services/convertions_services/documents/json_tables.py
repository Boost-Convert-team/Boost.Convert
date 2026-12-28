import json
from collections.abc import Iterable, Mapping, Sequence
from os import PathLike

from Blueprints.services.convertions_services.documents.tabular_data import SheetTable


JSON_ENCODINGS = ("utf-8-sig", "cp1252")
DEFAULT_TABLE_NAME = "Planilha1"
KEY_COLUMN = "chave"
VALUE_COLUMN = "valor"
MAX_EXACT_INTEGER = 10**15
INVALID_TABLE_MESSAGE = "JSON invalido para tabela."


def read_json_content(input_path: str | PathLike[str]) -> object:
    with open(input_path, "rb") as file:
        data = file.read()

    for encoding in JSON_ENCODINGS:
        try:
            return json.loads(data.decode(encoding), parse_constant=lambda _name: None)
        except UnicodeDecodeError:
            continue
        except (json.JSONDecodeError, RecursionError) as exc:
            raise ValueError("JSON invalido.") from exc

    raise ValueError("JSON invalido.")


def build_json_table(content: object, name: str = DEFAULT_TABLE_NAME) -> SheetTable:
    if isinstance(content, Mapping):
        return SheetTable(name, build_mapping_rows(content))

    if isinstance(content, list) and content:
        return SheetTable(name, build_list_rows(content))

    raise ValueError(INVALID_TABLE_MESSAGE)


def build_json_sheets(content: object, default_name: str = DEFAULT_TABLE_NAME) -> list[SheetTable]:
    if is_group_of_tables(content):
        return [SheetTable(name, build_list_rows(rows)) for name, rows in content.items()]

    return [build_json_table(content, default_name)]


def is_group_of_tables(content: object) -> bool:
    return (
        isinstance(content, Mapping)
        and len(content) > 1
        and all(is_record_list(value) for value in content.values())
    )


def build_list_rows(items: Sequence[object]) -> list[list[object]]:
    if all(isinstance(item, Mapping) for item in items):
        return build_record_rows(items)

    if all(isinstance(item, list) for item in items):
        return [[to_cell_value(value) for value in item] for item in items]

    return [[VALUE_COLUMN], *([to_cell_value(item)] for item in items)]


def build_mapping_rows(content: Mapping[str, object]) -> list[list[object]]:
    if not content:
        raise ValueError(INVALID_TABLE_MESSAGE)

    values = list(content.values())
    record_lists = [name for name, value in content.items() if is_record_list(value)]

    if len(record_lists) == 1:
        return build_wrapped_record_rows(content, record_lists[0])

    if is_column_group(values):
        return [list(content), *(list(row) for row in zip(*values))]

    if all(isinstance(value, Mapping) and value for value in values):
        return build_keyed_rows(content)

    return build_record_rows([content])


def build_wrapped_record_rows(content: Mapping[str, object], records_name: str) -> list[list[object]]:
    shared_values = {name: value for name, value in content.items() if name != records_name}
    records = [
        {**record, **{get_free_name(name, record): value for name, value in shared_values.items()}}
        for record in content[records_name]
    ]

    return build_record_rows(records)


def get_free_name(name: str, record: Mapping[str, object]) -> str:
    while name in record:
        name = f"_{name}"

    return name


def build_keyed_rows(content: Mapping[str, Mapping[str, object]]) -> list[list[object]]:
    row_keys = list(next(iter(content.values())))

    if all(key.isdigit() for key in row_keys) and all(list(value) == row_keys for value in content.values()):
        return [
            list(content),
            *([to_cell_value(column[key]) for column in content.values()] for key in row_keys),
        ]

    return build_record_rows(
        [{get_free_name(KEY_COLUMN, record): key, **record} for key, record in content.items()]
    )


def build_record_rows(records: Iterable[Mapping[str, object]]) -> list[list[object]]:
    flat_records = [dict(iter_flat_items(record)) for record in records]
    columns = list(dict.fromkeys(name for record in flat_records for name in record))

    if not columns:
        raise ValueError(INVALID_TABLE_MESSAGE)

    return [columns, *([record.get(name) for name in columns] for record in flat_records)]


def iter_flat_items(record: Mapping[str, object], prefix: str = "") -> Iterable[tuple[str, object]]:
    for name, value in record.items():
        if isinstance(value, Mapping) and value:
            yield from iter_flat_items(value, f"{prefix}{name}.")
        else:
            yield f"{prefix}{name}", to_cell_value(value)


def is_record_list(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, Mapping) for item in value)


def is_column_group(values: Sequence[object]) -> bool:
    if not all(isinstance(value, list) and value for value in values):
        return False

    has_only_scalars = not any(isinstance(item, (Mapping, list)) for value in values for item in value)

    return has_only_scalars and len({len(value) for value in values}) == 1


def to_cell_value(value: object) -> object:
    if isinstance(value, (Mapping, list)):
        return json.dumps(value, ensure_ascii=False) if value else None

    if isinstance(value, int) and not isinstance(value, bool) and abs(value) >= MAX_EXACT_INTEGER:
        return str(value)

    return value
