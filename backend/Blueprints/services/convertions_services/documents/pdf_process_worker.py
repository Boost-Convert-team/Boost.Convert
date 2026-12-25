import importlib
import json
import os
import sys

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_process import convert_with_clear_errors


LOWER_PRIORITY = 10
MAX_MEMORY_BYTES = 2048 * 1024 * 1024


def main() -> int:
    if sys.platform == "linux":
        limit_resources()

    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    request = json.loads(sys.stdin.buffer.read())
    convert_function = getattr(importlib.import_module(request["module"]), request["function"]).__wrapped__

    try:
        convert_with_clear_errors(
            convert_function,
            request["input_path"],
            request["output_path"],
            request["options"],
        )
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), flush=True)
        return 1

    return 0


def limit_resources() -> None:
    import resource

    os.nice(LOWER_PRIORITY)
    _soft_limit, hard_limit = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY_BYTES, hard_limit))


if __name__ == "__main__":
    sys.exit(main())
