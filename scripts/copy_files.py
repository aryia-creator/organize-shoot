#!/usr/bin/env python3
"""Check a copy plan. With --copy, copy the files and check each copy against its original.

Originals are only ever opened for reading. It only writes to files it makes itself. No file is ever replaced, moved or deleted.
Copies go into "Media (not finished)". It is renamed to "Media" when every copy matched.
Stopped halfway? Run it again with --copy --resume. Whole copies are kept. It names a half copy, and the owner moves it out.
"""
import argparse, csv, errno, hashlib, io, os, re, shutil, sys, tempfile, time
from pathlib import Path

from common import HALF, HOME, is_link, list_files, nfc, online_only, same, tidy

FOLDERS = ["01 A-Roll", "02 B-Roll", "03 Audio", "04 Photos", "05 Final Exports"]
GONE = (errno.ENOSPC, errno.EDQUOT, errno.EIO, errno.ENXIO, errno.ENODEV)  # the drive is full, failing or gone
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


SAFE = getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)  # never open a link


def read(path):
    """Open a real file for reading. A link is refused, also one that shows up at the last moment."""
    if is_link(path): raise OSError(0, "it is a link now, not a real file", str(path))
    f = os.fdopen(os.open(path, SAFE | os.O_RDONLY), "rb")
    if os.name == "nt" or os.path.samestat(os.fstat(f.fileno()), os.lstat(path)): return f
    f.close(); raise OSError(0, "something else swapped it", str(path))


def digest(path):
    h = hashlib.sha256()
    with read(path) as f:
        for block in iter(lambda: f.read(1 << 22), b""): h.update(block)
    return h.hexdigest()


def shared(path):
    """A link, or a file that shares its data with another file. Editing it would change the other one."""
    return is_link(path) or not path.is_file() or path.stat().st_nlink > 1


LATER = "This cannot see changes made after that. If another program or person may have changed these folders, run this again with --copy --resume to check them again."
LINKED = "this is linked to another file, not a separate copy. Ask the owner to move it"


def mark(path):
    """Changes whenever a file is swapped or written to, so a file is read again only when it has to be."""
    s = os.lstat(path); return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


DIFFERENT = "a different file with this name is already there. Ask the owner to move it"


def check_old(src, dst):
    """Compare a file from an earlier run with its original. It is only read, never changed or moved."""
    if shared(dst) or os.path.samefile(src, dst): return LINKED, None
    first, seen, h = mark(src), mark(dst), hashlib.sha256()
    with read(src) as i, read(dst) as o:
        while True:
            a, b = i.read(1 << 22), o.read(1 << 22)
            if a != b: return DIFFERENT, None
            if not a: return None, dict(original=first, copy=seen, hash=h.hexdigest())
            h.update(a)


def copy_new(src, dst):
    """Copy into a file that this makes itself, then read it back. A file that is already there is never opened for writing."""
    first, h = mark(src), hashlib.sha256()
    with read(src) as i:
        try: fd = os.open(dst, SAFE | os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError: return "another program just put a file with this name here. Ask the owner to move it", None
        with os.fdopen(fd, "r+b") as o:
            for block in iter(lambda: i.read(1 << 22), b""): h.update(block); o.write(block)
            o.flush(); os.fsync(fd)
            date = os.fstat(i.fileno())
            try: os.utime(fd if os.utime in os.supports_fd else dst, ns=(date.st_atime_ns, date.st_mtime_ns))  # Windows cannot swap a file that is open
            except OSError as e:  # some drives refuse dates, and that is fine
                if e.errno in GONE: raise
            seen = mark(dst); o.seek(0); back = hashlib.sha256()
            for block in iter(lambda: o.read(1 << 22), b""): back.update(block)
            if back.digest() != h.digest() or shared(dst) or (os.name != "nt" and not os.path.samestat(os.fstat(fd), os.lstat(dst))):
                return "the copy does not match, or something else changed it", None
    return None, dict(original=first, copy=seen, hash=h.hexdigest())


def settle(where, made, targets, full=False):
    """The last word on every copy and its original. A file that changed since it was read is read again in full.
    With full, every original and copy is read again, because some programs change a file without changing its date.
    Ends only after a pass over the whole folder in which nothing had changed, and one more fast look at every file.
    No program can see a change that comes after its last look, so the message at the end says when that was."""
    for turn in range(6):
        again = full and turn == 0
        found = list_files(where); inside = [*found[0], *found[1]]; names = {same(p) for p in inside}
        bad, still = [f"{p}: not in this plan" for p in inside if same(p) not in targets], True
        for n, m in enumerate(made, 1):
            if again and (n % 25 == 0 or n == len(made)): print(f"final check {n} of {len(made)}", flush=True)
            copy = where / m["name"]
            if same(m["name"].as_posix()) not in names or shared(copy): bad.append(f"{m['name']}: missing, or linked to another file"); continue
            for key, path, why in (("original", m["src"], "its original changed after it was copied"), ("copy", copy, "this is not the same as its original. Something else changed it")):
                try:
                    if is_link(path): raise OSError(0, "it is a link now, not a real file")
                    now = mark(path)
                    if now == m[key] and not again: continue
                    still = False
                    if digest(path) != m["hash"]: bad.append(f"{m['name']}: {why}")
                    m[key] = now  # from before the reading, so a change during the reading shows up in the next pass
                except OSError as e: bad.append(f"{m['name']}: the {key} cannot be read any more ({e.strerror})")
        if bad: return bad
        try:
            if still and all(mark(m["src"]) == m["original"] and mark(where / m["name"]) == m["copy"] for m in made): return []
        except OSError: pass  # something went away just now, and the next pass says what
    return ["another program keeps changing these files. Close it, or pause syncing, then run this again with --copy --resume"]


def finish(half, media):
    """Renaming a folder fails if a file, a link or a folder with files has the new name, so nothing can be replaced."""
    for wait in (0, 1, 2, 4):
        time.sleep(wait)
        if os.path.lexists(media): return f"a {media.name} folder showed up while copying. Ask the owner"
        try: os.rename(half, media); return
        except OSError as e: why = e.strerror
    return f"{half.name} could not be renamed to {media.name} ({why}). The final check was not done, so do not use this folder yet. Close any window or app that shows it, pause syncing, then run this again with --copy --resume"


def only_one_run(root, folder):
    """Stop a second copy into the same folder. The computer lets go of this lock when a run ends or crashes."""
    st = root.stat(); (HOME / "locks").mkdir(parents=True, exist_ok=True)
    f = open(HOME / "locks" / hashlib.sha256(f"{st.st_dev} {st.st_ino} {same(folder)}".encode()).hexdigest()[:20], "a+")
    try:
        if os.name == "nt": import msvcrt; f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else: import fcntl; fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: sys.exit("STOP\nAnother copy into this folder is still running. Wait for it to finish.")
    return f


def main():
    a = argparse.ArgumentParser()
    a.add_argument("shoot"); a.add_argument("plan")
    a.add_argument("--copy", action="store_true"); a.add_argument("--resume", action="store_true")
    a.add_argument("--folder", default="Media")
    a = a.parse_args()
    root = Path(a.shoot).expanduser().resolve()
    if not root.is_dir(): sys.exit(f"STOP\nThis is not a folder: {root}")
    media, half = root / a.folder, root / (a.folder + HALF)
    if media.parent != root or name_problem(a.folder, Path(a.folder)): sys.exit("STOP\n--folder must be a plain folder name")
    if any(is_link(p) for m in (media, half) for p in (m, *(m / f for f in FOLDERS))): sys.exit(f"STOP\n{a.folder} is a link to another place. Use another folder name.")
    lock = only_one_run(root, a.folder) if a.copy else None  # kept until this run ends
    files, links, hidden = list_files(root, [a.folder, half.name])
    everything = {**files, **{nfc(k): None for k in links}}
    shot_list = root / ("Shot List.xlsx" if a.folder == "Media" else f"Shot List - {a.folder}.xlsx")
    if a.resume and media.exists(): everything.pop(nfc(shot_list.name), None)  # made after this very copy
    problems, targets, used, jobs = [], set(), set(), []
    for r in read_csv(a.plan):
        key = tidy(r["source"])
        if r["folder"] == LEAVE:
            hit = {k for k in everything if k == key or k.startswith(key + "/")}
            if not hit: problems.append(f"not found in the shoot folder: {r['source']}")
            if hit & used: problems.append(f"listed twice: {r['source']}")
            used |= hit; continue
        src, dst = everything.get(key), half / r["folder"] / r["new_name"]
        if not src: problems.append(f"{'this is a link, not a real file' if key in everything else 'not found in the shoot folder'}: {r['source']}"); used.add(key); continue
        if online_only(src.stat()): problems.append(f"online only, make it available offline first: {r['source']}")
        else:
            try:
                with open(src, "rb") as f: f.read(1)
            except OSError as e: problems.append(f"cannot be opened ({e.strerror}): {r['source']}")
        why = name_problem(r["new_name"], src)
        if why: problems.append(f"{r['new_name']}: this name {why}")
        if r["folder"] not in FOLDERS: problems.append(f"not one of the five folders: {r['folder']}")
        if os.name == "nt" and letters(dst) > 255: problems.append(f"the full path is too long for Windows, use a shorter name: {r['new_name']}")
        name = same(r["folder"] + "/" + r["new_name"])
        if name in targets: problems.append(f"same new name twice: {r['new_name']}")
        if key in used: problems.append(f"listed twice: {r['source']}")
        targets.add(name); used.add(key); jobs.append((src, dst))
    left = sorted(set(everything) - used)
    problems += [f"not in the plan: {k}" for k in left]
    if left: problems.append(f"Every file needs a row. Files that stay where they are get the folder {LEAVE} and no new name.")
    if not jobs and not problems: print("Plan is OK. There is nothing to copy: every file stays where it is."); return
    if os.path.lexists(media) and not a.resume: problems.append(f"a {a.folder} folder is already there, ask the owner")
    if os.path.lexists(shot_list) and not a.resume: problems.append(f"{shot_list.name} is already there, ask the owner to move or rename it")
    old = {d for _, d in jobs if os.path.lexists(d)}  # copies from the run that stopped. A file that shows up later is not one of them.
    if os.path.lexists(half):
        if os.path.lexists(media): problems.append(f"both {media.name} and {half.name} are there, ask the owner")
        elif not a.resume: problems.append(f"{half.name} is there from a copy that stopped. Carry on with --copy --resume")
        inside = list_files(half)
        extra = [p for p in [*inside[0], *inside[1]] if same(p) not in targets]
        if a.resume: problems += [f"this copy is not whole: {d.relative_to(root)}. Ask the owner to look at it and move it out of the shoot folder. Then run this again, and it is copied from the start" for s, d in jobs if d in old and not is_link(d) and d.stat().st_size != s.stat().st_size]
        if extra: problems.append(f"{half.name} has files that are not in this plan, ask the owner: " + ", ".join(extra[:10]))
    elif a.resume and media.exists():  # it was finished already, so only check it
        if problems: sys.exit("STOP\n" + "\n".join(problems))
        made = [dict(name=d.relative_to(half), src=s, original=mark(s), copy=None, hash=digest(s)) for s, d in jobs]
        bad = settle(media, made, targets)
        if bad: sys.exit("STOP\n" + "\n".join(bad) + f"\nTo repair it, move the wrong files out, rename {media.name} to {half.name}, and run this again.")
        print(f"DONE. All {len(jobs)} copies matched their originals when both were read in full for the final check. {LATER}"); return
    try: os.rmdir(tempfile.mkdtemp(dir=root, prefix=".organize-shoot-test-"))
    except OSError: problems.append("this folder is read only, so nothing can be copied into it")
    need = sum(s.stat().st_size for s, d in jobs if not (a.resume and d.is_file() and d.stat().st_size == s.stat().st_size))
    free = shutil.disk_usage(root).free
    if hidden: print(f"{len(hidden)} hidden files or folders are not part of this: " + ", ".join(hidden[:10]))
    print(f"{len(jobs)} files to copy, {len(everything) - len(left) - len({s for s, d in jobs})} left where they are. Needs {max(need, 0) / 1e9:.2f} GB, free {free / 1e9:.2f} GB.")
    if need + 1e9 > free and need > free * 0.9: problems.append("not enough free space")
    if problems: sys.exit("STOP\n" + "\n".join(problems))
    if not a.copy:
        print("Plan is OK. Nothing copied yet. Show the owner and wait for a yes.")
        return
    for f in FOLDERS: (half / f).mkdir(parents=True, exist_ok=True)
    bad, made, full = 0, [], False
    for n, (src, dst) in enumerate(jobs, 1):
        try: why, done = check_old(src, dst) if dst in old else copy_new(src, dst)
        except OSError as e: why, full = f"{e.strerror or e}. Original: {src.relative_to(root)}", e.errno in GONE or not half.exists()
        if why: bad += 1
        else: made.append(dict(name=dst.relative_to(half), src=src, **done))
        print(f"{n} of {len(jobs)}", f"PROBLEM, {why}:" if why else "copied, first check OK:", dst.relative_to(half), flush=True)
        if full: break  # the drive is full, failing or gone, so trying the rest would only leave empty files
    if bad: sys.exit(f"STOP\nCopying stopped. {len(made)} of {len(jobs)} files passed their first check. {bad} had a problem. The final check of all files was not done, so do not use {half.name} yet. This program only reads originals, it never writes to them.")
    why = "\n".join(settle(half, made, targets, full=True))
    began = time.monotonic(); why = why or finish(half, media)
    if why: sys.exit("STOP\n" + why)
    try: why = settle(media, made, targets, full=time.monotonic() - began > 0.9)  # the rename had to wait, so read everything once more
    except (SystemExit, OSError) as e: why = [str(e)]  # something in it cannot be opened
    if why:
        try: os.rename(media, half); where = half.name
        except OSError: where = media.name
        sys.exit("STOP\n" + "\n".join(why) + f"\nDo not use {where} yet. Ask the owner to move those files out of it" + (", then run this again with --copy --resume." if where == half.name else "."))
    print(f"DONE. All {len(jobs)} copies matched their originals when both were read in full for the final check. They are in {media.name}. {LATER}")


try: main()
except OSError as e: sys.exit(f"STOP\nA file or drive could not be used: {e.strerror}, {e.filename}. Check that the drive is connected, then run this again. If it was copying, add --copy --resume.")
