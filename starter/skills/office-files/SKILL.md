---
name: office-files
description: Making or changing real Word (.docx) and Excel (.xlsx) files, and reading data out of them, with Python.
---

`python-docx` and `openpyxl` are installed. Write a small Python script into the working folder with write_file, run it with run_command, then open the result once more with read_file and compare it with the wish (cells with new formulas look empty there; that is no mistake). Delete the script at the end.

**Word**
```python
from docx import Document
from docx.shared import Pt, Cm
d = Document()                      # or Document("old.docx") to change one
d.styles["Normal"].font.name = "Calibri"; d.styles["Normal"].font.size = Pt(11)
d.add_heading("Title", 0)           # 0 is the title; 1 to 3 are the headings a table of contents finds
d.add_paragraph("Text")
d.add_paragraph("Point", style="List Bullet")
t = d.add_table(rows=1, cols=2, style="Light Grid Accent 1")
t.rows[0].cells[0].text = "Name"
d.save("result.docx")
```

**Excel**
```python
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
wb = Workbook(); ws = wb.active; ws.title = "Costs"
ws.append(["Item", "Price", "Pieces", "Total"])
ws.append(["Paper", 4.5, 10, "=B2*C2"])   # numbers as numbers, sums as formulas
for c in ws[1]: c.font = Font(bold=True)
ws.freeze_panes = "A2"; ws.column_dimensions["A"].width = 24
wb.save("result.xlsx")
```

- Changing a file: load it, change only what was asked, save under a new name. Keep the original.
- openpyxl does not calculate. `load_workbook(f, data_only=True)` gives the values Excel saved last; a file you just made has none yet, so check formulas by doing the sum in Python as well.
- Formulas always in English with commas, also for a Czech Excel: `=SUM(A1,B1)`, `=IF(A1>5,"yes","no")`. Excel translates them itself; `=SUMA(A1;B1)` is an error.
- Dates as `datetime.date` with `cell.number_format = "DD.MM.YYYY"`. Czech and German text needs nothing special.
- In an **existing** Word file use only styles it has: `[s.name for s in d.styles]`. "List Bullet", "Heading 1" or a table style can be missing there and then raise KeyError.
- openpyxl loses text boxes and shapes when it saves. If the file has some, say so before you change it.
- An existing Word text is split into runs. Replace inside `run.text` where you can, because setting `paragraph.text` loses bold and italic.
- PowerPoint is not installed here. Say so and offer Word or a web page.
