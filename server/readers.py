"""Turns a file into text for the model."""
from pathlib import Path


def as_text(path):
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n\n".join(f"[page {i}]\n{pg.extract_text() or ''}" for i, pg in enumerate(PdfReader(p).pages, 1))
    if ext == ".docx":
        from docx import Document
        d = Document(str(p))
        rows = ["\t".join(c.text for c in r.cells) for t in d.tables for r in t.rows]
        return "\n".join([x.text for x in d.paragraphs] + rows)
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        out = []
        for ws in load_workbook(p, read_only=True, data_only=True):
            out.append(f"[sheet {ws.title}]")
            out += ["\t".join("" if v is None else str(v) for v in row) for row in ws.iter_rows(values_only=True)]
        return "\n".join(out)
    b = p.read_bytes()
    if b"\0" in b[:4096] and not b.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError("This is not a text file.")
    for enc in (("utf-16",) if b.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp1250")):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf8", "replace")
