#!/usr/bin/env python3
"""Check a copy plan. With --copy, copy the files and prove each copy matches. Never replaces a file."""
import argparse, csv, hashlib, shutil, sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")
FOLDERS = ["01 A-Roll", "02 B-Roll", "03 Audio", "04 Photos", "05 Final Exports"]

def digest(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

ap = argparse.ArgumentParser()
ap.add_argument("shoot"); ap.add_argument("plan")
ap.add_argument("--copy", action="store_true"); ap.add_argument("--folder", default="Media")
args = ap.parse_args()
root = Path(args.shoot).resolve()
media = root / args.folder
if media.parent != root: sys.exit("--folder must be a plain name")
rows = list(csv.DictReader(open(args.plan, newline="", encoding="utf-8-sig")))
problems, seen, jobs = [], set(), []
for r in rows:
    src, dst = (root / r["source"]).resolve(), media / r["folder"] / r["new_name"]
    if root not in src.parents or not src.is_file(): problems.append(f"not found: {r['source']}"); continue
    if r["folder"] not in FOLDERS or Path(r["new_name"]).name != r["new_name"]: problems.append(f"bad target: {r['folder']}/{r['new_name']}")
    if str(dst).lower() in seen: problems.append(f"same name twice: {dst.name}")
    seen.add(str(dst).lower()); jobs.append((src, dst))
if media.exists(): problems.append(f"a {args.folder} folder is already there, ask the owner")
planned = {s for s, _ in jobs}
for p in sorted(root.rglob("*")):
    if p.is_file() and not p.name.startswith(".") and media not in p.parents and p not in planned:
        print("not in plan:", p.relative_to(root))
need, free = sum(s.stat().st_size for s, _ in jobs), shutil.disk_usage(root).free
print(f"{len(jobs)} files, needs {need / 1e6:.1f} MB, free {free / 1e9:.1f} GB")
if need > free * 0.95: problems.append("not enough space")
if problems: sys.exit("STOP\n" + "\n".join(problems))
if not args.copy:
    print("Plan is OK. Nothing copied yet. Show the owner and wait for a yes.")
    sys.exit(0)
for f in FOLDERS: (media / f).mkdir(parents=True)
bad = 0
for src, dst in jobs:
    before = digest(src)
    with open(src, "rb") as i, open(dst, "xb") as o: shutil.copyfileobj(i, o, 1 << 20)
    shutil.copystat(src, dst)
    ok = digest(dst) == before == digest(src)
    bad += not ok
    print("match" if ok else "DOES NOT MATCH", dst.relative_to(root))
sys.exit(1 if bad else 0)
