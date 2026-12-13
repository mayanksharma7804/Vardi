"""Tiny PDF writer for tests (Helvetica, ASCII text, one string per line).

Real notification PDFs go into the eval set; this keeps unit tests self-contained.
"""

from __future__ import annotations


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _page_ops(lines: list[str]) -> list[str]:
    ops = ["BT", "/F1 11 Tf", "14 TL", "50 780 Td"]
    for line in lines:
        ops.append(f"({_escape(line)}) Tj T*")
    ops.append("ET")
    return ops


def _table_ops(heading: list[str], table: list[list[str]], widths: list[int]) -> list[str]:
    """Heading lines, then a ruled grid (one stroke per cell edge) with text in each cell."""
    ops = _page_ops(heading)
    row_h, x0 = 18, 40
    top = 780 - 14 * len(heading) - 20
    xs = [x0]
    for w in widths:
        xs.append(xs[-1] + w)
    ys = [top - i * row_h for i in range(len(table) + 1)]
    ops.append("0.5 w")
    for y in ys:
        ops.append(f"{xs[0]} {y} m {xs[-1]} {y} l S")
    for x in xs:
        ops.append(f"{x} {ys[0]} m {x} {ys[-1]} l S")
    for r, row in enumerate(table):
        for c, cell in enumerate(row):
            if cell:
                ops.append(f"BT /F1 9 Tf {xs[c] + 3} {ys[r] - 13} Td ({_escape(cell)}) Tj ET")
    return ops


def make_table_pdf(pages: list[tuple[list[str], list[list[str]]]], widths: list[int]) -> bytes:
    """Each page: (heading lines, table rows). Every page uses the same column widths."""
    return _build([_table_ops(h, t, widths) for h, t in pages])


def make_pdf(pages: list[list[str]], *, info: dict[str, str] | None = None) -> bytes:
    """``info`` becomes the document information dictionary, e.g. {"CreationDate": "D:2026..."}."""
    return _build([_page_ops(lines) for lines in pages], info)


def _build(page_ops: list[list[str]], info: dict[str, str] | None = None) -> bytes:
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # placeholder, filled below
    pages_obj = add(b"")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    for ops in page_ops:
        stream = "\n".join(ops).encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page = add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>" % (pages_obj, font, content)
        )
        kids.append(page)
    info_obj = add(b"<< " + b" ".join(f"/{k} ({_escape(v)})".encode("latin-1") for k, v in info.items())
                   + b" >>") if info else None
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_obj
    objects[pages_obj - 1] = (
        b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
        + b"] /Count %d >>" % len(kids)
    )

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    info_ref = b" /Info %d 0 R" % info_obj if info_obj else b""
    out += b"trailer\n<< /Size %d /Root %d 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, catalog, info_ref, xref)
    return bytes(out)
