import csv
import re
from io import StringIO

import pandas as pd

from Blueprints.services.convertions_services.documents.text_encoding_preservation import (
    TextPath,
    read_utf8_lines_preserving_text,
)


CSV_DELIMITERS = ",;\t|"
CSV_SNIFF_SAMPLE_CHARS = 8192
INTEGER_PATTERN = re.compile(r"^-?(0|[1-9]\d{0,14})$")
DECIMAL_PATTERN = re.compile(r"^-?(0|[1-9]\d*)\.\d+$")


def read_csv_preserving_text(input_path: TextPath) -> pd.DataFrame:
    text = "".join(read_utf8_lines_preserving_text(input_path))
    return pd.read_csv(
        StringIO(text),
        sep=detect_csv_delimiter(text),
        dtype=str,
        keep_default_na=False,
    )


def detect_csv_delimiter(text: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(text[:CSV_SNIFF_SAMPLE_CHARS], delimiters=CSV_DELIMITERS)
    except csv.Error:
        return ","

    return dialect.delimiter


def to_spreadsheet_values(data_frame: pd.DataFrame) -> pd.DataFrame:
    return data_frame.map(to_spreadsheet_value)


def to_spreadsheet_value(value: object) -> object:
    if not isinstance(value, str):
        return value

    if INTEGER_PATTERN.match(value):
        return int(value)

    if DECIMAL_PATTERN.match(value):
        return float(value)

    return value


def read_excel_preserving_values(input_path: TextPath) -> pd.DataFrame:
    return pd.read_excel(input_path, dtype=object)


def to_display_text(value: object) -> str:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return ""

    return str(value)
