#!/usr/bin/env python3
"""Pull timed frames from videos and put 12 on each sheet. Photos go 12 to a sheet too.

Only reads the footage. Run it again after a stop and it carries on where it left off.
"""
import argparse, hashlib, io, json, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import HOME, is_link, list_files, online_only
try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    sys.exit("STOP: run setup.py first, then use the Python it prints.")

VIDEO = set(".mp4 .mov .m4v .mxf .avi .mkv .mts .m2ts .mpg .mpeg .webm .3gp .insv .360 .wmv".split())
PHOTO = set(".jpg .jpeg .png .heic .heif .tif .tiff .webp .gif .bmp".split())
BOXES = set(".mp4 .mov .m4v .3gp .insv .360 .m4a".split())  # files made of parts that start with their own size
AUDIO = set(".wav .mp3 .m4a .aac .aif .aiff .flac .ogg".split())
Image.MAX_IMAGE_PIXELS = None
CHECKS = 2  # goes up when the checks get better, so files seen by older checks are looked at again
DAMAGE = re.compile(r"partial file|invalid data|invalid nal|error while decoding|corrupt|truncat|ended prematurely|do not match", re.I)  # other messages are normal for camera files


def ffmpeg():
    try:
        path = json.loads((HOME / "tools.json").read_text(encoding="utf-8"))["ffmpeg"]
        if Path(path).is_file(): return path
    except (OSError, ValueError, KeyError, TypeError): pass
    sys.exit("STOP: FFmpeg is missing. Run setup.py first.")


def run(*cmd, text=False, wait=300):
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=wait,
                          **(dict(text=True, encoding="utf-8", errors="replace") if text else {}))


def probe(path):
    """Length in seconds and pictures a second (None for sound only), read from what FFmpeg says about the file."""
    said = run(FFMPEG, "-nostdin", "-hide_banner", "-i", str(path), text=True).stderr
    streams = re.findall(r"^\s*Stream #\d+:\d+.*?: (Video|Audio): (.*)$", said, re.M)
    if not streams: raise RuntimeError("damaged, or not a format this can open")
    m = re.search(r"^\s*Duration: (\d+):(\d+):([\d.]+)", said, re.M)
    length = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    video = [text for kind, text in streams if kind == "Video" and "(attached pic)" not in text]
    if not video: return length, None
    fps = re.search(r"([\d.]+)(k?) (?:fps|tbr)", video[0])
    return length, (float(fps[1]) * (1000 if fps[2] else 1) if fps else 0) or 25.0


def cut_off(path):
    """MP4, MOV, MXF, WAV, AIFF and AVI files say how big their parts are. True if the file ends before its last part."""
    size, at = path.stat().st_size, 0
    with open(path, "rb") as f:
        top = f.read(64)
        if top[:13] == bytes.fromhex("060e2b34020501010d01020101"):  # MXF: its first part says where the last part starts
            skip = 17 + (top[16] & 127 if top[16] > 128 else 0)
            return int.from_bytes(top[skip + 24:skip + 32], "big") >= size
        while at + 8 <= size:
            f.seek(at); head = f.read(16)
            if head[:4] in (b"RIFF", b"FORM"):
                long = int.from_bytes(head[4:8], "little" if head[:4] == b"RIFF" else "big")
                if long in (0, 0xFFFFFFFF): return False  # the recorder never filled it in
                at += 8 + long + long % 2
                if at > size + 1: return True
                continue
            long = int.from_bytes(head[:4], "big")
            if not re.fullmatch(rb"[A-Za-z0-9 ]{4}", head[4:8]) or path.suffix.lower() not in BOXES: return False
            if long == 1 and len(head) == 16: long = int.from_bytes(head[8:16], "big")
            if long < 8: return False  # 0 means: this part runs to the end of the file
            at += long
            if at > size: return True
    return False


def sound(path, said_length):
    """Play the whole file without a speaker. Gives back its real length, and True if it looks damaged."""
    r = run(FFMPEG, "-nostdin", "-hide_banner", "-v", "warning", "-progress", "pipe:1", "-i", str(path), "-map", "0:a:0", "-f", "null", "-", text=True, wait=3600)
    times = re.findall(r"^out_time_us=(\d+)", r.stdout, re.M)
    real = int(times[-1]) / 1e6 if times else 0.0
    if not real: raise RuntimeError("damaged, no sound could be read")
    guess = "stimating duration" in r.stderr  # the file does not say how long it is
    short = not guess and real < said_length - max(1, said_length * 0.01)
    return round(real, 2), bool(r.returncode or DAMAGE.search(r.stderr) or short or cut_off(path))


def gap_for(length):
    return 2 if length < 60 else 3 if length <= 300 else 5 if length <= 600 else 10


def picture(path, *when, flip=""):
    r = run(FFMPEG, "-nostdin", "-v", "error", *when, "-i", str(path), "-map", "0:V:0", "-frames:v", "1",
            "-vf", "scale=640:640:force_original_aspect_ratio=decrease" + flip, "-f", "image2pipe", "-c:v", "png", "-")
    harm = bool(DAMAGE.search(r.stderr.decode("utf-8", "replace")))
    if r.returncode or not r.stdout: return None, harm
    return Image.open(io.BytesIO(r.stdout)).convert("RGB"), harm


def before(path, t, back):
    """The last picture in the few seconds before t. A phone or screen recording can hold one picture for a while."""
    start = max(0.0, t - back)
    return picture(path, "-ss", f"{start:.3f}", "-t", f"{t - start + 0.001:.3f}", flip=",reverse")


def grab(path, t):
    """The picture at time t, and True if the file looked damaged there."""
    pic, harm = picture(path, "-ss", f"{t:.3f}")
    if pic: return pic, harm
    pic, harm2 = before(path, t, 10)
    return (None if harm2 else pic), harm or harm2  # damaged here means this time was not really seen


def grab_last(path, length, last):
    """Read on to the real end of the file, because some clips are longer than they say."""
    pic, harm = picture(path, "-ss", f"{max(0.0, length - 1):.3f}", "-t", "30", flip=",reverse")
    if pic: return pic, harm
    pic, harm2 = grab(path, last)
    return pic, harm or harm2


def write(path, data):
    """Write to a new file, then swap it in. A link at this name is replaced, never followed."""
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "wb") as f: f.write(data)
    os.replace(tmp, path)


def clock(t, exact):
    m, s = divmod(t, 60); h, m = divmod(int(m), 60)
    return (f"{h}:" if h else "") + (f"{m:02d}:{s:05.2f}" if exact else f"{m:02d}:{int(s):02d}")


def draw(title, cells, path):
    """cells is a list of (label, picture)."""
    w, h = cells[0][1].size
    cols = 4 if w >= h else 6
    cw = 1600 // cols; ch = min(cw * 2, max(40, round(cw * h / w)))
    sheet = Image.new("RGB", (cw * cols, 34 + (ch + 30) * -(-len(cells) // cols)), "black")
    d = ImageDraw.Draw(sheet)
    if hasattr(FONT, "getlength"):
        while FONT.getlength(title) > cw * cols - 16: title = "..." + title[9:]
    d.text((8, 5), title, fill="white", font=FONT)
    for k, (text, picture) in enumerate(cells):
        x, y = (k % cols) * cw, 34 + (k // cols) * (ch + 30)
        d.text((x + 6, y + 2), text, fill="yellow", font=FONT)
        fit = ImageOps.contain(picture, (cw - 4, ch))
        sheet.paste(fit, (x + (cw - 4 - fit.width) // 2, y + 28))
    data = io.BytesIO(); sheet.save(data, "JPEG", quality=88); write(path, data.getvalue())


def do_clip(clip, rel, out, a):
    length, fps = probe(clip)
    if not length: raise RuntimeError("its length could not be read")
    if not fps:
        real, harm = sound(clip, length)
        return dict(file=rel, kind="sound only", seconds=real, damaged=harm)
    start, end = max(0.0, a.start or 0.0), min(a.end if a.end is not None else length, length)
    if start >= end: raise RuntimeError(f"the clip is only {length:.1f} seconds long")
    gap = 1 / a.fps if a.fps else gap_for(length)
    last = max(0.0, length - 1.5 / fps)
    times = [round(start + i * gap, 3) for i in range(int((end - start) / gap) + 1) if start + i * gap < end]
    if end >= length:  # always finish on the last frame
        if last - times[-1] > 0.05: times.append(round(last, 3))
        else: times[-1] = round(max(start, last), 3)
    stem = stem_for(rel) + (f"_{start:g}-{end:g}s_{1 / gap:g}fps" if a.fps or a.start or a.end else "")
    total, count, missing, sheets, damaged = -(-len(times) // 12), 0, [], [], cut_off(clip)
    with ThreadPoolExecutor(4) as pool:
        for i in range(total):  # one sheet at a time, so a long clip does not fill the memory
            part = times[i * 12:i * 12 + 12]
            frames = list(zip(part, pool.map(lambda t: grab_last(clip, length, t) if end >= length and t == times[-1] else grab(clip, t), part)))
            missing += [t for t, (f, _) in frames if f is None]; damaged |= any(harm for _, (_, harm) in frames)
            cells = [(clock(t, bool(a.fps) or t != int(t)), f) for t, (f, _) in frames if f is not None]
            if not cells: continue
            p = out / f"{stem}_{i + 1:03d}.jpg"
            draw(f"{rel}   sheet {i + 1} of {total}", cells, p); sheets.append(p.name); count += len(cells)
    if not sheets: raise RuntimeError("no pictures could be read, the file may be damaged or a camera format this cannot open")
    return dict(file=rel, kind="video", seconds=round(length, 2), gap=gap, frames=count, missing=missing, damaged=damaged, sheets=sheets)


def stem_for(rel):
    rel, key = "/".join(rel.split("/")[-2:]), rel
    """A short, safe sheet name. The code keeps two clips with the same name apart."""
    return re.sub(r"[^A-Za-z0-9.-]+", "_", rel)[-50:].strip("_.") + "_" + hashlib.sha1(key.encode("utf-8", "replace")).hexdigest()[:6]


def do_photos(photos, out):
    done, cells, names, sheet = [], [], [], 0
    for n, (rel, p) in enumerate(photos, 1):
        try:
            with Image.open(p) as im:
                im.draft("RGB", (1280, 1280))
                pic = ImageOps.contain(ImageOps.exif_transpose(im).convert("RGB"), (640, 640))
            names.append(rel); cells.append((f"{len(cells) + 1}", ImageOps.pad(pic, (640, 640))))
        except Exception as e: done.append(dict(file=rel, kind="photo", error=str(e)[:200]))
        if len(cells) == 12 or (cells and n == len(photos)):
            sheet += 1; name = f"photos_{sheet:03d}.jpg"
            draw(f"Photos, sheet {sheet}. File names are in index.json", cells, out / name)
            done += [dict(file=f, kind="photo", sheets=[name], number=k) for k, f in enumerate(names, 1)]
            cells, names = [], []
    return done


def good_sheet(path):
    try:
        if is_link(path): return False
        with Image.open(path) as im: im.load()
        return True
    except Exception: return False


def save(index, path): write(path, json.dumps(index, indent=1, ensure_ascii=False).encode("utf-8", "replace"))


def main():
    global FFMPEG, FONT
    a = argparse.ArgumentParser()
    a.add_argument("source"); a.add_argument("out")
    a.add_argument("--start", type=float); a.add_argument("--end", type=float); a.add_argument("--fps", type=float)
    a.add_argument("--skip", action="append", default=[], help="a folder that is already sorted, to leave out. Can be used more than once.")
    a = a.parse_args()
    FFMPEG = ffmpeg()
    try: FONT = ImageFont.load_default(size=22)
    except TypeError: FONT = ImageFont.load_default()
    src, out = Path(a.source).expanduser().resolve(), Path(a.out).expanduser().resolve()
    if not src.exists(): sys.exit(f"STOP: this path does not exist: {src}")
    work = (HOME / "work").resolve()
    if work not in out.parents: sys.exit(f"STOP: sheets may only go in a folder inside {work}, so they can never land on top of footage.")
    if src == work or work in src.parents: sys.exit("STOP: this is the work folder, not a shoot.")

    if src.is_file():  # a closer look at one clip
        if is_link(Path(a.source).expanduser()): sys.exit("STOP: this is a link, not the real file.")
        out.mkdir(parents=True, exist_ok=True)
        try: r = do_clip(src, src.as_posix(), out, a)  # the full path keeps two cards with the same clip names apart
        except Exception as e: sys.exit(f"FAILED {src.name}: {e}")
        if r["kind"] == "sound only": print("There is no picture in this file, only sound.")
        for s in r.get("sheets", []): print(out / s)
        if r.get("missing"): sys.exit(f"NOT FULLY WATCHED. No picture at these seconds: {r['missing']}")
        if r.get("damaged"): sys.exit("LOOKS DAMAGED. Parts of this file could not be read, so it may end early.")
        return

    if a.start or a.end or a.fps: sys.exit("STOP: --start, --end and --fps are for one clip, not a folder.")
    if src in work.parents: sys.exit("STOP: pick the shoot folder, not the whole home folder or drive.")
    found, links, hidden = list_files(src, a.skip)
    if not found: sys.exit("STOP: there are no files in this folder." + (f" It does have hidden ones: {hidden[:10]}" if hidden else ""))
    away = [rel for rel, p in found.items() if online_only(p.stat())]
    if away: sys.exit(f"STOP: {len(away)} files are online only, not on this computer yet. Ask the owner to make the folder available offline, then run this again.\n" + "\n".join(away[:20]))
    out.mkdir(parents=True, exist_ok=True)
    path = out / "index.json"
    try: old = {r["file"]: r for r in json.loads(path.read_text(encoding="utf-8"))}
    except (OSError, ValueError, KeyError): old = {}
    index, photos = [], []
    for n, (rel, p) in enumerate(found.items(), 1):
        kind, st = p.suffix.lower(), p.stat()
        stamp, was = [str(p), st.st_size, st.st_mtime_ns, CHECKS], old.get(rel, {})
        if kind in PHOTO: photos.append((rel, p)); print(f"{n} of {len(found)} {rel}: photo", flush=True); continue
        if was.get("stamp") == stamp and "error" not in was and not was.get("missing") and all(good_sheet(out / s) for s in was.get("sheets", [])): r = was
        else:
            try:
                if not st.st_size: raise RuntimeError("the file is empty")
                if kind in VIDEO: r = do_clip(p, rel, out, a)
                elif kind in AUDIO:
                    real, harm = sound(p, probe(p)[0]); r = dict(file=rel, kind="sound", seconds=real, damaged=harm)
                else: r = dict(file=rel, kind="not opened")
            except Exception as e: r = dict(file=rel, kind="video" if kind in VIDEO else "sound" if kind in AUDIO else "not opened", error=str(e)[:300])
        r["stamp"] = stamp; index.append(r); save(index, path)
        print(f"{n} of {len(found)} {rel}:", f"FAILED, {r['error']}" if "error" in r else f"{r['kind']}, {r.get('seconds', 0)}s, {len(r.get('sheets', []))} sheets" if "seconds" in r else r["kind"], flush=True)
    index += do_photos(photos, out) + [dict(file=rel, kind="link, not followed") for rel in links]; save(index, path)

    sheets = sorted({s for r in index for s in r.get("sheets", [])})
    broken, partly, harmed = [r for r in index if "error" in r], [r for r in index if r.get("missing")], [r for r in index if r.get("damaged")]
    print(f"\nDONE{', WITH PROBLEMS' if broken or partly or harmed else ''}. {len(found)} files, {len(sheets)} sheets to open in {out}")
    for title, rows in (("Could not be read", broken), ("NOT FULLY WATCHED, some pictures are missing", partly), ("LOOKS DAMAGED, part of the file cannot be read, so it may end early", harmed), ("Not opened, not a video, photo or sound this can read", [r for r in index if r["kind"] == "not opened" and "error" not in r]), ("Links to files kept somewhere else, not followed", [r for r in index if r["kind"].startswith("link")])):
        if rows: print(f"{title}: {len(rows)}"); [print("  ", r["file"], r.get("error", ""), r.get("missing") or "") for r in rows]
    if hidden: print(f"Hidden files or folders, left alone: {len(hidden)}\n   " + "\n   ".join(hidden[:20]))
    if broken or partly or harmed: sys.exit(2)


main()
