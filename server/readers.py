"""Turns a file into text for the model."""
import io
from functools import lru_cache
from pathlib import Path

SLOW = {".pdf", ".docx", ".xlsx", ".xlsm"}  # these take up to seconds to read, so the last few stay in memory until the file changes


def as_text(path):
    p = Path(path)
    if p.suffix.lower() in SLOW:
        st = p.stat()
        return _slow(str(p), st.st_mtime_ns, st.st_size)
    return of_bytes(p.suffix, p.read_bytes())


def start(path, most):
    """The first letters of a file for a message, with a word about the rest: a model that is not told takes the piece for the whole."""
    p, big = Path(path), 0
    if p.suffix.lower() not in SLOW and p.stat().st_size > 40 * most:  # not gigabytes into memory for a few pages
        with open(p, "rb") as f:
            b, big = f.read(8 * most), p.stat().st_size
        text = of_bytes(p.suffix, b[:len(b) // 2 * 2] if b.startswith((b"\xff\xfe", b"\xfe\xff")) else b[:b.rfind(b"\n") + 1] or b)
    else:
        text = as_text(path)
    if not text.strip():
        return "(The file is empty.)" if not p.stat().st_size else "(There is no text in it.)"
    if len(text) <= most:
        return text
    return text[:most] + f"\n(Cut here: these are only the first {most:,} characters of {f'{big:,} bytes' if big else f'{len(text):,}'}. You have not seen the rest; say so when it matters.)"


@lru_cache(maxsize=12)
def _slow(path, _changed, _size):
    return of_bytes(Path(path).suffix, Path(path).read_bytes())


def of_bytes(ext, b):
    """The text of a file whose content is already in memory."""
    ext = ext.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n\n".join(f"[page {i}]\n{pg.extract_text() or ''}" for i, pg in enumerate(PdfReader(io.BytesIO(b)).pages, 1))
    if ext == ".docx":
        from docx import Document
        d = Document(io.BytesIO(b))
        rows = ["\t".join(c.text for c in r.cells) for t in d.tables for r in t.rows]
        return "\n".join([x.text for x in d.paragraphs] + rows)
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        out = []
        for ws in load_workbook(io.BytesIO(b), read_only=True, data_only=True):
            out.append(f"[sheet {ws.title}]")
            out += ["\t".join("" if v is None else str(v) for v in row) for row in ws.iter_rows(values_only=True)]
        return "\n".join(out)
    if b"\0" in b[:4096] and not b.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError("This is not a text file.")
    for enc in (("utf-16",) if b.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp1250")):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf8", "replace")
