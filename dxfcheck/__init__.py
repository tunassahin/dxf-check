"""dxf-check: check a 2D DXF before it goes to the laser or the CNC router."""

from ._version import __version__
from .check import FEEDS, Contour, Issue, Report, Settings, check, feed_for
from .reader import Drawing, Edge, arc, bulge_edge, line, read_dxf

__all__ = ["FEEDS", "Contour", "Drawing", "Edge", "Issue", "Report", "Settings", "arc", "bulge_edge", "check",
           "check_file", "feed_for", "line", "read_dxf", "summary"]


def check_file(path, **settings) -> Report:
    """Read and check a DXF file. Keyword arguments go to Settings (thickness, material, feed ...)."""
    with open(path, "rb") as f:
        return check(read_dxf(f.read()), Settings(**settings))


def summary(rep: Report) -> str:
    """The report as plain text, as the command line prints it."""
    b = rep.bbox
    n_open = sum(not c.closed for c in rep.contours)
    holes = sum(len(p["holes"]) for p in rep.parts)
    t = rep.time
    out = [f"Units: {rep.units}" + "".join(f"\nNote: {n}" for n in rep.notes),
           "Entities: " + (", ".join(f"{n} {k}" for k, n in sorted(rep.entities.items())) or "none"),
           f"Size: {b[2] - b[0]:.2f} x {b[3] - b[1]:.2f} mm",
           f"Parts: {len(rep.parts)}, holes: {holes}, open contours: {n_open}",
           f"Net part area: {sum(p['area'] for p in rep.parts):.1f} mm2",
           f"Cut length: {rep.cut_length:.1f} mm, pierces: {rep.pierces}, travel: {rep.travel:.1f} mm",
           f"Time at {rep.feed / 1000:.2f} m/min: {t['total']:.1f} s "
           f"(cutting {t['cutting']:.1f}, piercing {t['piercing']:.1f}, travel {t['travel']:.1f})"]
    if rep.issues:
        out.append(f"\n{len(rep.issues)} issue{'s' if len(rep.issues) > 1 else ''}:")
        out += [f"  [{i.kind}] {i.message}" for i in rep.issues]
    else:
        out.append("\nNo issues found.")
    return "\n".join(out)
