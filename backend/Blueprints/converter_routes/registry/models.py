from dataclasses import dataclass
from typing import Callable


SAME_AS_INPUT_EXTENSION = None


@dataclass(frozen=True)
class SimpleConverterRoute:
    blueprint_name: str
    url_rule: str
    allowed_extensions: tuple[str, ...]
    convert_function: Callable
    output_extension: str | None
    tool_name: str
    pro_only: bool = False

    @property
    def endpoint(self) -> str:
        return self.blueprint_name
