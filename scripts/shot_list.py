#!/usr/bin/env python3
"""Turn shots.csv into a Shot List spreadsheet in the shoot folder. Never replaces a file."""
import csv, sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")
root = Path(sys.argv[1]).resolve()
rows = list(csv.DictReader(open(sys.argv[2], newline="", encoding="utf-8-sig")))
keys = ["new_name", "folder", "original", "start", "end", "what_happens"]
heads = ["New file name", "Folder", "Original file", "Start", "End", "What happens"]
if not rows or any(k not in rows[0] for k in keys): sys.exit("shots.csv needs columns: " + ",".join(keys))
for old in ("Shot List.xlsx", "Shot List.csv"):
    if (root / old).exists(): sys.exit(f"{old} is already there. Ask the owner.")
try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
except ImportError:
    out = root / "Shot List.csv"
    with open(out, "x", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow(heads); w.writerows([r[k] for k in keys] for r in rows)
else:
    out = root / "Shot List.xlsx"
    wb = Workbook(); ws = wb.active; ws.title = "Shot List"
    ws.append(heads)
    for r in rows:
        ws.append([r[k] for k in keys])
        for c in ws[ws.max_row]: c.data_type = "s" if c.value else c.data_type
    for c in ws[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="333333")
    for col, width in zip("ABCDEF", (58, 18, 34, 13, 13, 70)): ws.column_dimensions[col].width = width
    for line in ws.iter_rows():
        for c in line: c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    wb.save(out)
print(f"{len(rows)} rows saved to {out}")
