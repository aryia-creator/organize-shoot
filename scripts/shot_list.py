#!/usr/bin/env python3
"""Turn shots.csv into a Shot List spreadsheet in the shoot folder. Never replaces a file."""
import csv, io, json, math, os, re, sys
from pathlib import Path

from common import HALF, JUNK, is_link, nfc, tidy
try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
except ImportError:
    sys.exit("STOP: run setup.py first, then use the Python it prints.")

KEYS = ["new_name", "folder", "original", "start", "end", "what_happens"]
HEADS = ["New file name", "Folder", "Original file", "Start", "End", "What happens"]
WIDTHS = (58, 18, 34, 13, 13, 70)

if len(sys.argv) not in (4, 5): sys.exit('Use: shot_list.py "<shoot folder>" "<plan.csv>" "<shots.csv>" ["Media 2"]')
root = Path(sys.argv[1]).expanduser().resolve()
media = root / (sys.argv[4] if len(sys.argv) == 5 else "Media")
out = root / ("Shot List.xlsx" if media.name == "Media" else f"Shot List - {media.name}.xlsx")


def read(path, need):
    path = Path(path)
    try:
        reader = csv.DictReader(io.StringIO(path.read_bytes().decode("utf-8-sig"), newline=""), strict=True); rows = list(reader)
    except UnicodeDecodeError: sys.exit(f"STOP: save {path.name} as UTF-8.")
    except csv.Error as e: sys.exit(f"STOP: {path.name} is broken near line {reader.line_num}: {e}")
    if not rows or sorted(reader.fieldnames) != sorted(need): sys.exit(f"STOP: {path.name} needs rows, and exactly these columns: " + ",".join(need))
    return rows


rows = read(sys.argv[3], KEYS)
plan = {(r["folder"], nfc(r["new_name"] or "")): tidy(r["source"]) for r in read(sys.argv[2], ["source", "folder", "new_name"])}
try: index = {nfc(r["file"]): r.get("seconds") for r in json.loads((Path(sys.argv[2]).parent / "sheets" / "index.json").read_text(encoding="utf-8"))}
except (OSError, ValueError): sys.exit("STOP: sheets/index.json is missing next to the plan. Run frames.py on the shoot folder again.")
TIME = re.compile(r"\d\d:[0-5]\d:[0-5]\d")
for n, r in enumerate(rows, 1):
    if None in r or None in r.values(): sys.exit(f"STOP: row {n} has too many or too few parts. Put quotes around text with a comma.")
    if not all(r[k].strip() for k in ("new_name", "folder", "original", "what_happens")): sys.exit(f"STOP: row {n} has an empty box. Only the times may be empty.")
    source = plan.get((r["folder"], nfc(r["new_name"])))
    if source != tidy(r["original"]): sys.exit(f"STOP: row {n}, the plan says {r['folder']}/{r['new_name']} is a copy of {source}, not of {r['original']}")
    if (r["start"] or r["end"]) and not (TIME.fullmatch(r["start"]) and TIME.fullmatch(r["end"]) and r["start"] <= r["end"]): sys.exit(f"STOP: row {n} needs times like 00:01:05, with the start before the end.")
    if nfc(source) not in index: sys.exit(f"STOP: row {n}, {source} is not in sheets/index.json. Run frames.py on the shoot folder again.")
    if index[nfc(source)]:
        if not r["end"]: sys.exit(f"STOP: row {n} needs a start and an end time.")
        h, m, sec = map(int, r["end"].split(":"))
        if h * 3600 + m * 60 + sec > math.ceil(index[nfc(source)]): sys.exit(f"STOP: row {n} ends at {r['end']}, but {source} is only {index[nfc(source)]} seconds long.")
if (root / (media.name + HALF)).exists(): sys.exit("STOP: the copy is not finished. Run copy_files.py with --copy --resume first.")
there = [p for p in media.rglob("*") if not p.name.startswith(".") and p.name.lower() not in JUNK]
if is_link(media) or any(is_link(p) or (p.is_file() and p.stat().st_nlink > 1) for p in there): sys.exit("STOP: a file in the finished folder is linked to another file, so it is not a separate copy. Ask the owner about it.")
copied = {nfc(p.relative_to(media).as_posix()) for p in there if p.is_file()}
listed = {nfc(f"{r['folder']}/{r['new_name']}") for r in rows}
gone = {f"{f}/{n}" for f, n in plan if n} - copied
if gone: sys.exit("STOP: these files in the plan are not in the finished folder:\n" + "\n".join(sorted(gone)))
if copied - listed: sys.exit("STOP: these copied files have no row:\n" + "\n".join(sorted(copied - listed)))
if listed - copied: sys.exit("STOP: these rows match no copied file:\n" + "\n".join(sorted(listed - copied)))
if os.path.lexists(out): sys.exit(f"STOP: {out.name} is already there. Ask the owner to move or rename it.")

wb = Workbook(); ws = wb.active; ws.title = "Shot List"
ws.append(HEADS)
for r in rows:
    ws.append([re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", r[k]) for k in KEYS])
    for c in ws[ws.max_row]:
        if c.value: c.data_type = "s"  # plain text, so a name that starts with = is never run as a formula
for c in ws[1]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="333333")
for col, width in zip("ABCDEF", WIDTHS): ws.column_dimensions[col].width = width
for line in ws.iter_rows():
    for c in line: c.alignment = Alignment(wrap_text=True, vertical="top")
ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
data = io.BytesIO(); wb.save(data)
try:
    with open(out, "xb") as f: f.write(data.getvalue())  # "x" can only make a new file
except FileExistsError: sys.exit(f"STOP: {out.name} is already there. Ask the owner to move or rename it.")
print(f"DONE. {len(rows)} rows saved to {out}")
