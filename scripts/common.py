"""Small helpers the other scripts share."""
import os, stat, sys, unicodedata
from pathlib import Path

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"): stream.reconfigure(encoding="utf-8", errors="replace")

HOME = Path.home() / ".organize-shoot"
HALF = " (not finished)"  # copies wait in "Media (not finished)" until every one of them matches
JUNK = {"thumbs.db", "desktop.ini", "$recycle.bin", "system volume information", ".ds_store", ".localized", ".spotlight-v100", ".trashes", ".trash",
        ".fseventsd", ".temporaryitems", ".documentrevisions-v100", ".apdisk", ".volumeicon.icns", ".dropbox", ".dropbox.cache", ".dropbox.attr", ".tmp.drivedownload", ".tmp.driveupload"}


def nfc(text): return unicodedata.normalize("NFC", text)


def same(text):
    """Mac and Windows treat these names as one file: Cafe.mp4, cafe.mp4, and two ways to store an accent."""
    return nfc(nfc(text).casefold())


def tidy(source):
    """The way a path inside the shoot is written in the plan."""
    key = nfc(source.replace("\\", "/") if os.name == "nt" else source).rstrip("/")
    return key[2:] if key.startswith("./") else key


def is_link(path):
    """A shortcut to another place, also a Windows junction (Python before 3.12 has no check for those)."""
    try: st = os.lstat(path)
    except OSError: return False
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) in (0xA0000003, 0xA000000C)


def online_only(st):
    """True when Dropbox, Drive or iCloud shows the file but has not downloaded it."""
    return bool(getattr(st, "st_flags", 0) & 0x40000000 or getattr(st, "st_file_attributes", 0) & 0x441000)


def list_files(root, skip=()):
    """The files in the shoot as {path inside the shoot: full path}, plus links and hidden items, which are left alone."""
    files, links, hidden, skip = {}, [], [], {same(s) for s in skip}

    def stop(e): sys.exit(f"STOP\nThis folder could not be read: {e.filename}\nThe computer may need permission to open it.")

    for here, folders, names in os.walk(root, onerror=stop):
        here = Path(here); inside = []
        for n in sorted(folders) + sorted(names):
            p = here / n; rel = p.relative_to(root).as_posix()
            if n.lower() in JUNK or n.startswith("._") or (here == root and n in folders and same(n) in skip): continue
            if n.startswith("."): hidden.append(rel)
            elif is_link(p): links.append(rel)
            elif n in folders: inside.append(n)
            elif nfc(rel) in files: sys.exit(f"STOP\nTwo files have names that look the same: {rel}\nAsk the owner to rename one of them.")
            else: files[nfc(rel)] = p
        folders[:] = inside
    return files, links, hidden
