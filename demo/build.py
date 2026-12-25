"""Puts the rates into window.html, for the connector and for the page on tunasahin.com.

    python -m demo.build ../tunassahin.github.io/_includes/dxf-price.html
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .pricing import RATES


def window() -> str:
    html = Path(__file__).with_name("window.html").read_text(encoding="utf-8")
    return re.sub(r"/\*RATES\*/.*?/\*END\*/", lambda _: json.dumps(RATES), html, count=1)


def window_document() -> str:
    """The window as a page of its own, talking to the chat it is shown in."""
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>Price a DXF</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            "<style>html, body { margin: 0; background: transparent; }</style>"
            f"<script>window.DQ_CHAT = true;</script></head><body>\n{window()}</body></html>\n")


if __name__ == "__main__":
    # Jekyll would read double braces in the script as its own
    Path(sys.argv[1]).write_text("{% raw %}" + window() + "{% endraw %}\n", encoding="utf-8")
