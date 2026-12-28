"""The demo's price for a laser-cut part. Every rate here is made up; a real shop puts its own in RATES."""

from __future__ import annotations

import math

from dxfcheck import Settings, check, read_dxf

RATES = {
    "materials": {"mild-steel": {"name": "Mild steel", "density": 7850, "eur_per_kg": 1.6},
                  "stainless": {"name": "Stainless", "density": 7900, "eur_per_kg": 4.5},
                  "aluminium": {"name": "Aluminium", "density": 2700, "eur_per_kg": 5.0}},
    "thicknesses": [1, 2, 3, 5],        # mm
    "machine_eur_h": 90,                # laser with operator
    "setup_eur": 15,                    # once per order
    "margin_mm": 5,                     # sheet left around each part
    "markup": 0.25,
}

# With these the part can't be cut as drawn, so there is no price. Everything else is only a warning.
STOPS = {"incomplete", "open", "crossing", "junction", "dimension-scale", "dimension-text"}
MAX_EDGES = 20_000


def cents(x: float) -> float:
    return math.floor(x * 100 + 0.5) / 100


def price(width: float, height: float, seconds: float, material: str, thickness: float, quantity: int) -> dict:
    """Material, cutting and setup in euros for the whole order. window.html has the same sum in JavaScript."""
    m = RATES["materials"][material]
    sheet = (width + 2 * RATES["margin_mm"]) * (height + 2 * RATES["margin_mm"])            # mm2
    k = quantity * (1 + RATES["markup"])
    material_eur = cents(sheet * thickness * 1e-9 * m["density"] * m["eur_per_kg"] * k)
    cutting_eur = cents(seconds / 3600 * RATES["machine_eur_h"] * k)
    total = cents(material_eur + cutting_eur + RATES["setup_eur"])
    return {"material": material_eur, "cutting": cutting_eur, "setup": float(RATES["setup_eur"]),
            "total": total, "each": cents(total / quantity)}


def outline(rep) -> str:
    """Every contour as one SVG path, y down, from the top left corner of the drawing."""
    x0, _, _, y1 = rep.bbox
    return "".join("M" + "L".join(f"{x - x0:.2f} {y1 - y:.2f}" for x, y in c.poly) + ("Z" if c.closed else "")
                   for c in rep.contours)


def quote(data: bytes, name: str, material: str, thickness: float, quantity: int) -> dict:
    """Read a DXF and price it. Raises ValueError with a sentence the user can act on."""
    if material not in RATES["materials"]:
        raise ValueError(f"Material must be one of {', '.join(RATES['materials'])}.")
    if thickness not in RATES["thicknesses"]:
        raise ValueError(f"This demo has rates for {', '.join(map(str, RATES['thicknesses']))} mm sheet.")
    if not 1 <= quantity <= 10_000:
        raise ValueError("Quantity must be between 1 and 10,000.")
    dwg = read_dxf(data)
    if len(dwg.edges) > MAX_EDGES:
        raise ValueError(f"This demo stops at {MAX_EDGES:,} lines and arcs; the drawing has {len(dwg.edges):,}.")
    rep = check(dwg, Settings(thickness=thickness, material=material))
    if not rep.contours:
        raise ValueError("Nothing to cut found in this drawing.")
    w, h = rep.bbox[2] - rep.bbox[0], rep.bbox[3] - rep.bbox[1]
    issues = [{"text": i.message, "stops": i.kind in STOPS} for i in rep.issues]
    ok = bool(rep.parts) and not any(i["stops"] for i in issues)
    return {"name": name, "width": w, "height": h, "cut": rep.cut_length, "pierces": rep.pierces,
            "seconds": rep.time["total"], "path": outline(rep), "issues": issues, "units": rep.units,
            "price": price(w, h, rep.time["total"], material, thickness, quantity) if ok else None}
