"""Turns a file into text for the model."""
import io
from functools import lru_cache
from pathlib import Path

SLOW = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"}  # these take up to seconds to read, so the last few stay in memory until the file changes


DOCS = {".pdf": "a PDF", ".docx": "a Word file", ".xlsx": "an Excel file", ".xlsm": "an Excel file", ".pptx": "a PowerPoint file"}  # read as text, but text written into them would destroy them


def encoding(raw):
    """How the text of a file is stored, so that a change does not turn it into something else for the other programs that read it."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16-le" if raw[0] == 0xff else "utf-16-be"
    for enc in ("utf-8", "cp1250"):
        try:
            raw.decode(enc)
            return "utf-8-sig" if enc == "utf-8" and raw.startswith(b"\xef\xbb\xbf") else enc
        except UnicodeDecodeError:
            pass
    return None


def ends(old, text):
    """The new text with the line ends of the old one. Lines that did not change keep their own, also in a file that has both kinds."""
    if "\r\n" not in old or "\r\n" in text:
        return text
    a, b = old.split("\n"), text.split("\n")
    last, most = b.pop(), "\r" if old.count("\r\n") * 2 >= old.count("\n") else ""
    a.pop()
    head = next((i for i, (x, y) in enumerate(zip(a, b)) if x.removesuffix("\r") != y), min(len(a), len(b)))
    tail = next((i for i, (x, y) in enumerate(zip(reversed(a[head:]), reversed(b[head:]))) if x.removesuffix("\r") != y), min(len(a), len(b)) - head)
    return "\n".join(a[:head] + [x + most for x in b[head:len(b) - tail]] + a[len(a) - tail:] + [last])


def lines(text):
    """The lines as an editor and a compiler count them. splitlines() also cuts at a form feed or U+2028: the numbers were wrong from there on, and the letter was missing in what the model read."""
    out = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return out[:-1] if out[-1] == "" else out


def alike(raw, text):
    """The bytes for a new text of a file that was raw before: the same encoding and the same line ends. A letter that the old encoding does not have makes it UTF-8."""
    if raw is None:
        return text.encode("utf8")
    enc = encoding(raw)
    text = ends(of_bytes("", raw), text) if enc else text
    mark = {"utf-16-le": b"\xff\xfe", "utf-16-be": b"\xfe\xff"}.get(enc, b"")
    try:
        return mark + text.encode(enc or "utf8")
    except UnicodeEncodeError:
        return text.encode("utf8")


def whole(ext, raw):
    """Would this file come back exactly as it is when its text is written again? Otherwise nobody may change it as text."""
    try:
        return ext.lower() not in DOCS and alike(raw, of_bytes(ext, raw)) == raw
    except ValueError:
        return False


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
    try:
        return _of_bytes(ext.lower(), b)
    except (OSError, ValueError):
        raise
    except Exception as e:  # each library has its own errors for a broken document
        raise ValueError(f"This file cannot be read, it seems to be damaged: {e}") from e


def _of_bytes(ext, b):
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
    if ext == ".pptx":
        import re
        import zipfile

        from lxml import etree
        try:
            z = zipfile.ZipFile(io.BytesIO(b))
        except zipfile.BadZipFile:
            raise ValueError("This is not a PowerPoint file, although its name says so.") from None
        out, a = [], "{http://schemas.openxmlformats.org/drawingml/2006/main}"
        for n, name in sorted((int(m[1]), m[0]) for m in map(re.compile(r"ppt/slides/slide(\d+)\.xml").fullmatch, z.namelist()) if m):
            root = etree.fromstring(z.read(name), etree.XMLParser(resolve_entities=False))
            out.append(f"[slide {n}]\n" + "\n".join(t for p in root.iter(a + "p") if (t := "".join(x.text or "" for x in p.iter(a + "t")))))
        return "\n\n".join(out)
    if b"\0" in b[:4096] and not b.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError("This is not a text file.")
    for enc in (("utf-16",) if b.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp1250")):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf8", "replace")
