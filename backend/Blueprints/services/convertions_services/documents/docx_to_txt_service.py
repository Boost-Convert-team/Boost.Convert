from Blueprints.services.convertions_services.documents.docx_content import DocxContent, DocxTable


def convert_docx_txt(input_path, output_path):
    with open(output_path, "w", encoding="utf-8") as file:
        file.writelines(f"{to_plain_text(block)}\n" for block in DocxContent(input_path).iter_blocks())


def to_plain_text(block: str | DocxTable) -> str:
    if isinstance(block, str):
        return block

    return "\n".join("\t".join(value.replace("\n", " ") for value in row) for row in block.rows)
