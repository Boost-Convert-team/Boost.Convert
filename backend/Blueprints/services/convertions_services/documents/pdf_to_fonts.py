import re


FONT_FAMILIES = {
    "ARIAL": "Arial",
    "HELVETICA": "Arial",
    "TIMES": "Times New Roman",
    "TIMESNEWROMAN": "Times New Roman",
    "COURIER": "Courier New",
    "COURIERNEW": "Courier New",
}


def get_font_family(name: str) -> str:
    base_name = re.split(r"[-,]", name.split("+")[-1])[0]
    base_name = re.sub(r"(?:\s?(?:Bold|Italic|Regular|Oblique))+$", "", base_name)
    base_name = re.sub(r"(?:PSMT|PS|MT)$", "", base_name)
    known_family = FONT_FAMILIES.get(base_name.replace(" ", "").upper())
    if known_family:
        return known_family

    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base_name) or name
