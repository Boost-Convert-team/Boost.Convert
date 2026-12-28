import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
API_KEY_NAME = "GOOGLE_PICKER_API_KEY"
CLIENT_ID_NAME = "GOOGLE_CLIENT_ID"
API_KEY_PATTERN = re.compile(r"AIza[0-9A-Za-z_-]{35}")
SERVICE_NAME = "boostconvert"


def main() -> None:
    if not ENV_PATH.is_file():
        sys.exit(f"Não encontrei {ENV_PATH}. Nada mudou.")

    if not dotenv_values(ENV_PATH).get(CLIENT_ID_NAME):
        sys.exit(f"Falta o {CLIENT_ID_NAME} em {ENV_PATH}: sem ele o botão não aparece. Nada mudou.")

    api_key = input("Chave de API do Google (começa com AIza): ").strip()

    if not is_api_key(api_key):
        sys.exit("Isso não parece uma chave de API do Google: são 39 caracteres e ela começa com AIza. Nada mudou.")

    save_api_key(ENV_PATH, api_key)
    subprocess.run(["systemctl", "restart", SERVICE_NAME], check=True)
    print("Pronto: o botão Google Drive está no ar. Abra o site e escolha um arquivo para conferir.")


def is_api_key(value: str) -> bool:
    return API_KEY_PATTERN.fullmatch(value) is not None


def save_api_key(env_path: Path, api_key: str) -> None:
    content = env_path.read_bytes().decode("utf-8")
    replace_file(env_path, set_variable(content, API_KEY_NAME, api_key))


def set_variable(content: str, name: str, value: str) -> str:
    assignment = re.compile(rf"\s*(export\s+)?{re.escape(name)}\s*=")
    kept = [line for line in content.split("\n") if not assignment.match(line)]
    kept_content = "\n".join(kept)
    separator = "" if not kept_content or kept_content.endswith("\n") else "\n"

    return f"{kept_content}{separator}{name}={value}\n"


def replace_file(path: Path, content: str) -> None:
    replacement = path.with_name(f"{path.name}.novo")
    replacement.touch(mode=0o600)

    try:
        replacement.write_bytes(content.encode("utf-8"))
        copy_access(path, replacement)
        os.replace(replacement, path)
    finally:
        replacement.unlink(missing_ok=True)


def copy_access(source: Path, target: Path) -> None:
    if hasattr(os, "chown"):
        owner = source.stat()
        os.chown(target, owner.st_uid, owner.st_gid)

    shutil.copymode(source, target)


if __name__ == "__main__":
    main()
