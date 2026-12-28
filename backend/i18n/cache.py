from collections.abc import Callable
from functools import lru_cache, wraps
from typing import ParamSpec, TypeVar

from i18n.languages import Language
from i18n.request_language import current_language

Parameters = ParamSpec("Parameters")
Result = TypeVar("Result")


def cached_by_language(
    maxsize: int,
) -> Callable[[Callable[Parameters, Result]], Callable[Parameters, Result]]:
    def decorate(build: Callable[Parameters, Result]) -> Callable[Parameters, Result]:
        @lru_cache(maxsize=maxsize)
        def build_in(language: Language, *args: Parameters.args, **kwargs: Parameters.kwargs) -> Result:
            return build(*args, **kwargs)

        @wraps(build)
        def read(*args: Parameters.args, **kwargs: Parameters.kwargs) -> Result:
            return build_in(current_language(), *args, **kwargs)

        return read

    return decorate
