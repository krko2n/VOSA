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
        try:
            d = Document(io.BytesIO(b))
        except ValueError:  # its own words name the place of the bytes in memory, another one each time, and the model would read the whole chat again
            raise ValueError("This is not a Word document, although its name says so.") from None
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
