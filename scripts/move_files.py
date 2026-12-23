#!/usr/bin/env python3
"""Check a plan. With --move, move the files into the clean folders. With --undo, put every file back.

It moves files by renaming them on the same drive. No copies, no extra space, and the video itself is never opened for writing.
It never replaces a file and never deletes one. Before the first move it saves a list of every old and new place, so --undo works.
Stopped halfway? Run it again with --move --resume.
"""
import argparse, csv, ctypes, errno, hashlib, io, json, os, re, sys, tempfile, time
from pathlib import Path

from common import HALF, HOME, is_link, list_files, nfc, online_only, same, tidy

FOLDERS = ["01 A-Roll", "02 B-Roll", "03 Audio", "04 Photos", "05 Final Exports"]
PROJECTS = {".prproj", ".drp", ".aep", ".fcpbundle", ".fcpxml", ".veg", ".avp"}  # edits that remember where the clips are
LEAVE = "LEAVE OUT"  # a plan row for a file or folder that stays where it is
COLUMNS = ["source", "folder", "new_name"]
RESERVED = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|com[\d¹²³]|lpt[\d¹²³])\s*(\..*)?", re.I)


def read_csv(path):
    raw = Path(path).read_bytes()
    try: text = raw.decode("utf-8-sig")
    except UnicodeDecodeError: sys.exit("STOP\nplan.csv is not saved as UTF-8. Save it again as UTF-8.")
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True); rows = list(reader)
    except csv.Error as e: sys.exit(f"STOP\nplan.csv is broken near line {reader.line_num}: {e}")
    if not rows: sys.exit("STOP\nplan.csv is empty.")
    if sorted(reader.fieldnames) != sorted(COLUMNS): sys.exit("STOP\nplan.csv needs exactly these columns: " + ",".join(COLUMNS))
    for n, r in enumerate(rows, 1):
        if None in r or None in r.values() or not r["source"] or not r["folder"] or bool(r["new_name"]) == (r["folder"] == LEAVE):
            sys.exit(f"STOP\nRow {n} of plan.csv is not right. It needs {','.join(COLUMNS)}. Put quotes around names with a comma. Only {LEAVE} rows have no new name.")
    return rows


def name_problem(name, src):
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', name): return 'uses a character Windows does not allow: < > : " / \\ | ? *'
    if name != name.strip() or name.endswith("."): return "starts or ends with a space or a dot"
    if RESERVED.fullmatch(name): return "is one Windows keeps for itself"
    if name.startswith("."): return "starts with a dot, so it would be hidden"
    if len(name) > 120 or len(name.encode("utf-8")) > 240: return "is too long, keep it under 120 letters"
    if Path(name).suffix.lower() != src.suffix.lower(): return f"must keep the ending {src.suffix or '(none)'}"


def letters(path): return len(str(path).encode("utf-16-le", "surrogatepass")) // 2  # the way Windows counts


def only_one_run(root, folder):
    """Stop a second move into the same folder. The computer lets go of this lock when a run ends or crashes."""
    st = root.stat(); (HOME / "locks").mkdir(parents=True, exist_ok=True)
    f = open(HOME / "locks" / hashlib.sha256(f"{st.st_dev} {st.st_ino} {same(folder)}".encode()).hexdigest()[:20], "a+")
    try:
        if os.name == "nt": import msvcrt; f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else: import fcntl; fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: sys.exit("STOP\nAnother move into this folder is still running. Wait for it to finish.")
    return f


def rename(src, dst):
    """Move one file on the same drive. A file that already has the new name is never replaced."""
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.renamex_np(os.fsencode(src), os.fsencode(dst), 4) == 0: return  # 4 = fail if the new name is taken
        e = ctypes.get_errno()
        if e not in (errno.ENOTSUP, errno.EINVAL): raise OSError(e, os.strerror(e), str(src))
    if os.path.lexists(dst): raise FileExistsError(errno.EEXIST, "a file with the new name is already there", str(dst))
    os.rename(src, dst)  # Windows also refuses a name that is taken


def size(path):
    """The size of a real file, or None when there is no real file here."""
    if is_link(path) or not path.is_file(): return None
    return path.stat().st_size


def save_log(log, data):
    with open(log, "x", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False, indent=1); f.flush(); os.fsync(f.fileno())


def read_log(log, root, folder):
    try: data = json.loads(log.read_text(encoding="utf-8")); same_place = os.path.samefile(data["shoot"], root) and data["folder"] == folder
    except FileNotFoundError: sys.exit(f"STOP\nThere is no list of moves for {folder}. Nothing was moved with this plan.")
    except (OSError, ValueError, KeyError, TypeError): sys.exit(f"STOP\nThe list of moves cannot be used: {log}")
    if not same_place: sys.exit("STOP\nThe list of moves belongs to another shoot folder.")
    files = [(root / f["from"], root / f["to"], f["size"]) for f in data["files"]]
    for a, b, _ in files:
        for p in (a, b):
            if ".." in p.relative_to(root).parts or not p.parent.resolve().is_relative_to(root): sys.exit("STOP\nThe list of moves points outside the shoot folder.")
    return files


def go(files, root, word):
    """Move every file from its first place to its second. Files that are already there are only checked."""
    bad = []
    for n, (a, b, want) in enumerate(files, 1):
        if not root.is_dir(): sys.exit(f"STOP\nThe drive went away after {n - 1} of {len(files)} files. Connect it again, then run this again{' with --undo' if word == 'put back' else ' with --move --resume'}.")
        why, here, there = None, size(a), size(b)
        if os.path.lexists(a) and os.path.lexists(b): why = "there is a file in the old place and in the new place. Ask the owner"
        elif here is None and there is None: why = "this file is gone from both places. Ask the owner"
        elif there is not None: why = None if there == want else "this file has a different size now. Ask the owner"
        else:
            try:
                b.parent.mkdir(parents=True, exist_ok=True); rename(a, b)
                if size(b) != want or os.path.lexists(a): why = "this file moved, but its size is not the same as in the plan. Ask the owner"
            except OSError as e:
                why = "this folder is on another drive, so it cannot be moved without a copy. Leave it out" if e.errno == errno.EXDEV else f"it could not be moved ({e.strerror}). Close any app that uses it"
        if why: bad.append(f"{a.relative_to(root)}: {why}")
        print(f"{n} of {len(files)}", f"PROBLEM, {why}:" if why else f"{word}:", b.relative_to(root), flush=True)
    return bad


def main():
    a = argparse.ArgumentParser()
    a.add_argument("shoot"); a.add_argument("plan")
    a.add_argument("--move", action="store_true"); a.add_argument("--resume", action="store_true"); a.add_argument("--undo", action="store_true")
    a.add_argument("--folder", default="Media")
    a = a.parse_args()
    if a.undo and (a.move or a.resume): sys.exit("STOP\nUse --undo on its own.")
    if a.resume and not a.move: sys.exit("STOP\nUse --move --resume together.")
    root = Path(a.shoot).expanduser().resolve()
    if not root.is_dir(): sys.exit(f"STOP\nThis is not a folder: {root}")
    media = root / a.folder
    if media.parent != root or name_problem(a.folder, Path(a.folder)): sys.exit("STOP\n--folder must be a plain folder name")
    if any(is_link(p) for p in (media, *(media / f for f in FOLDERS))): sys.exit(f"STOP\n{a.folder} is a link to another place. Use another folder name.")
    log = Path(a.plan).expanduser().resolve().parent / f"moves - {a.folder}.json"
    if log.is_relative_to(root): sys.exit("STOP\nKeep the plan in the work folder, not in the shoot folder.")
    lock = only_one_run(root, a.folder) if a.move or a.undo else None  # kept until this run ends

    if a.undo:
        files = read_log(log, root, a.folder)
        bad = go([(new, old, want) for old, new, want in files], root, "put back")
        if bad: sys.exit(f"STOP\n{len(files) - len(bad)} of {len(files)} files are back in their old place. These are not:\n" + "\n".join(bad) + "\nFix these, then run this again with --undo.")
        for f in (*(media / f for f in FOLDERS), media):
            try: os.rmdir(f)  # only works on an empty folder
            except OSError: pass
        os.replace(log, log.with_name(f"undone {time.strftime('%Y-%m-%d %H.%M.%S')} - {a.folder}.json"))
        print(f"DONE. All {len(files)} files are back in their old place with their old names."); return
    if a.resume:
        files = read_log(log, root, a.folder)
        planned = {(tidy(r["source"]), same(f"{r['folder']}/{r['new_name']}")) for r in read_csv(a.plan) if r["folder"] != LEAVE}
        if planned != {(nfc(o.relative_to(root).as_posix()), same(n.relative_to(media).as_posix())) for o, n, _ in files}: sys.exit("STOP\nplan.csv changed after the move started. Put the old plan back, or run this with --undo first.")
        return finish(files, root, a.folder)

    files, links, hidden = list_files(root, [a.folder])
    everything = {**files, **{nfc(k): None for k in links}}
    shot_list = root / ("Shot List.xlsx" if a.folder == "Media" else f"Shot List - {a.folder}.xlsx")
    problems, targets, used, jobs, cloud = [], set(), set(), [], 0
    for r in read_csv(a.plan):
        key = tidy(r["source"])
        if r["folder"] == LEAVE:
            hit = {k for k in everything if k == key or k.startswith(key + "/")}
            if not hit: problems.append(f"not found in the shoot folder: {r['source']}")
            if hit & used: problems.append(f"listed twice: {r['source']}")
            used |= hit; continue
        src, dst = everything.get(key), media / r["folder"] / r["new_name"]
        if not src: problems.append(f"{'this is a link, not a real file' if key in everything else 'not found in the shoot folder'}: {r['source']}"); used.add(key); continue
        st = src.stat(); cloud += online_only(st)
        if st.st_dev != root.stat().st_dev: problems.append(f"this is on another drive, leave it out: {r['source']}")
        why = name_problem(r["new_name"], src)
        if why: problems.append(f"{r['new_name']}: this name {why}")
        if r["folder"] not in FOLDERS: problems.append(f"not one of the five folders: {r['folder']}")
        if os.name == "nt" and letters(dst) > 255: problems.append(f"the full path is too long for Windows, use a shorter name: {r['new_name']}")
        name = same(r["folder"] + "/" + r["new_name"])
        if name in targets: problems.append(f"same new name twice: {r['new_name']}")
        if key in used: problems.append(f"listed twice: {r['source']}")
        targets.add(name); used.add(key); jobs.append((src, dst, st.st_size))
    left = sorted(set(everything) - used)
    problems += [f"not in the plan: {k}" for k in left]
    if left: problems.append(f"Every file needs a row. Files that stay where they are get the folder {LEAVE} and no new name.")
    if not jobs and not problems: print("Plan is OK. There is nothing to move: every file stays where it is."); return
    if os.path.lexists(log): problems.append("this move was already started. Use --move --resume to carry on, or --undo to put the files back")
    elif os.path.lexists(media) and (not media.is_dir() or any(list_files(media))): problems.append(f"a {a.folder} folder is already there, ask the owner")
    if os.path.lexists(root / (a.folder + HALF)): problems.append(f"{a.folder + HALF} is there from an older version of this skill that made copies. Ask the owner to move it out of the shoot folder")
    if os.path.lexists(shot_list): problems.append(f"{shot_list.name} is already there, ask the owner to move or rename it")
    try: os.rmdir(tempfile.mkdtemp(dir=root, prefix=".organize-shoot-test-"))
    except OSError: problems.append("this folder is read only, so nothing can be moved in it")
    if hidden: print(f"{len(hidden)} hidden files or folders are not part of this: " + ", ".join(hidden[:10]))
    edits = sorted({p for k in [*everything, *hidden] for p in [k, *map(str, Path(k).parents)] if Path(p).suffix.lower() in PROJECTS})
    if edits: print("WARNING: there are edit projects here: " + ", ".join(edits[:10]) + ". A project that uses these clips will say they are offline after the move. Tell the owner before you ask for a yes.")
    if cloud: print(f"{cloud} files are online only. They can be moved, but Claude could not watch them.")
    print(f"{len(jobs)} files to MOVE and rename, {len(everything) - len(left) - len(jobs)} left where they are. No copies are made, so no extra space is needed.")
    if problems: sys.exit("STOP\n" + "\n".join(problems))
    if not a.move:
        print("Plan is OK. Nothing has moved yet. Show the owner and wait for a yes."); return
    save_log(log, dict(shoot=str(root), folder=a.folder, files=[{"from": s.relative_to(root).as_posix(), "to": d.relative_to(root).as_posix(), "size": n} for s, d, n in jobs]))
    finish(jobs, root, a.folder)


def finish(files, root, folder):
    for f in FOLDERS: (root / folder / f).mkdir(parents=True, exist_ok=True)
    bad = go(files, root, "moved")
    if bad: sys.exit(f"STOP\n{len(files) - len(bad)} of {len(files)} files are in {folder}. These have a problem:\n" + "\n".join(bad) + "\nFix these, then run this again with --move --resume. Or put everything back with --undo.")
    print(f"DONE. All {len(files)} files are in {folder}, each with the same size as before. Changed your mind? Run this again with --undo.")


if __name__ == "__main__":
    try: main()
    except OSError as e: sys.exit(f"STOP\nA file or drive could not be used: {e.strerror}, {e.filename}. Check that the drive is connected. If files were already moving, run this again with --move --resume.")
