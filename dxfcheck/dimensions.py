"""The numbers on the drawing against what is drawn.

A dimension in a DXF normally shows the length it measures. The number can also be typed over, or
left out with a single space, and a dimension style can multiply it (DIMLFAC). Then people read one
size and the machine cuts another. Only a plain number is compared; "2 x 45°" or "see note" is not.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

LINEAR, DIAMETER, RADIUS = "linear", "diameter", "radius"
KINDS = {0: LINEAR, 1: LINEAR, 3: DIAMETER, 4: RADIUS}       # group code 70; 2, 5 and 6 are angles and ordinates
MAX_TEXT = 200

_CODES = re.compile(r"\\[AaCcFfHhQqTtWw][^;\\]*;|\\S[^;/#]*\^[^;/#]*;|\\[LlOoKk]|[{}]|%%[uUoO]")
_SIGNS = (("\\P", " "), ("\\~", " "), ("\\U+2205", "Ø"), ("%%c", "Ø"), ("%%C", "Ø"), ("%%p", "±"), ("%%P", "±"),
          ("%%d", "°"), ("%%D", "°"), ("⌀", "Ø"), ("ø", "Ø"), ("×", "x"), ("X", "x"), ("−", "-"))
_NUMBER = r"[0-9]{1,9}(?:[.,][0-9]{1,6})?|[.,][0-9]{1,6}"
_PLAIN = re.compile(rf"(?:[A-Za-z][A-Za-z0-9_]{{0,15}} *= *)?\(? *(?:([0-9]{{1,3}}) *x *)?([ØR]?) *({_NUMBER}) *(mm|in|\")? *"
                    rf"(?:± *(?:{_NUMBER})|[+-] *(?:{_NUMBER})(?: */? *[+-] *(?:{_NUMBER}))?|[A-Za-z]{{1,2}}[0-9]{{1,2}})? *\)?")


@dataclass
class Dimension:
    kind: str
    length: float          # drawn, in drawing units
    factor: float          # what the dimension style multiplies it with
    text: str              # typed over the number; "" shows the measured length, " " shows nothing
    x: float               # where the number stands, mm
    y: float


def clean(text: str) -> str:
    """The text without the formatting codes of the CAD program."""
    if len(text) > MAX_TEXT:
        return text
    text = _CODES.sub("", text)
    for a, b in _SIGNS:
        text = text.replace(a, b)
    return re.sub("[ \t]+", " ", text)


def decimals(number: str) -> int:
    return max(len(number) - 1 - number.replace(",", ".").find("."), 0) if "." in number or "," in number else 0


def short(v: float, places: int) -> str:
    """v with at most this many decimals, half rounded up, without zeros at the end."""
    k = 10 ** places
    n = math.floor(v * k + 0.5)
    tail = str(n % k).rjust(places, "0").rstrip("0")
    return str(n // k) + ("." + tail if tail else "")


def in_other_units(factor: float, scale: float) -> bool:
    """A drawing in inches may show millimetres, or the other way round. scale: drawing unit in mm."""
    return any(abs(factor * mm / scale - 1) < 1e-3 for mm in (1.0, 25.4, 304.8, 1000.0))


def compare(d: Dimension, units: str):
    """"same", "blank", "unread", or the number on the drawing (as text) with the length it should show."""
    text = clean(d.text)
    if d.text == "" or "<>" in text:
        return "same"
    if text.strip() == "":
        return "blank"
    m = _PLAIN.fullmatch(text.strip()) if len(text) <= MAX_TEXT else None
    if not m or (m[4] == "mm" and units != "mm") or (m[4] in ("in", '"') and units != "inch"):
        return "unread"
    length = d.length
    if m[2] == "Ø" and d.kind == RADIUS:
        length *= 2
    elif m[2] == "R" and d.kind != RADIUS:
        if d.kind == LINEAR:
            return "unread"
        length /= 2
    number, count = m[3], m[1]
    readings = [(float(number.replace(",", ".")), decimals(number))]
    if decimals(number) == 3:                          # 1,250 and 1.250 can also mean 1250
        readings.append((float(re.sub("[.,]", "", number)), 0))
    if count and not m[2]:                             # "4 x 25" can stand on one step or on all four
        readings += [(readings[0][0] * int(count), readings[0][1]), (float(count), 0)]
    for value, places in readings:
        for drawn in (length * d.factor, length):
            if abs(value - drawn) <= 0.5 * 10 ** -places + 1e-6 * max(1.0, value):
                return "same"
    if count and not m[2]:
        return "unread"
    return text.strip(), short(length, max(decimals(number) + 1, 2))
