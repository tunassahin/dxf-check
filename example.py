"""Worked example: check a bracket's first draft, then the fixed drawing, and compare cutting
times in three materials.

    python example.py
"""

from dxfcheck import FEEDS, check_file, summary

T = 3.0                                     # sheet thickness, mm


def main() -> None:
    for name in ("bracket-draft", "bracket"):
        print(f"=== examples/{name}.dxf, {T:g} mm mild steel")
        print(summary(check_file(f"examples/{name}.dxf", thickness=T)))
        print()
    print(f"Fixed bracket, {T:g} mm, example feeds for a 1.5 kW fibre laser:")
    for m in FEEDS:
        r = check_file("examples/bracket.dxf", thickness=T, material=m)
        print(f"  {m:<11} {FEEDS[m]['gas']}  {r.feed / 1000:5.2f} m/min  ->  {r.time['total']:5.1f} s per part")


if __name__ == "__main__":
    main()
