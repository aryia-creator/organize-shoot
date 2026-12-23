#!/usr/bin/env python3
"""Pull timed frames from videos and put 12 on each sheet. Only reads the videos."""
import argparse, io, json, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")
VIDEO = {".mp4", ".mov", ".m4v", ".mxf", ".avi", ".mkv", ".mts", ".m2ts", ".mpg", ".mpeg", ".webm", ".3gp", ".insv", ".lrv"}

def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=duration,avg_frame_rate:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    if not d.get("streams"):
        raise RuntimeError("no video found: " + r.stderr.strip()[:200])
    s = d["streams"][0]
    dur = float(s.get("duration") or d["format"]["duration"])
    n, m = (s.get("avg_frame_rate") or "25/1").split("/")
    fps = float(n) / float(m) if float(m) and float(n) else 25.0
    return dur, fps

def gap_for(dur):
    return 2 if dur < 60 else 3 if dur <= 300 else 5 if dur <= 600 else 10

def grab(path, t):
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1",
                        "-vf", "scale=640:640:force_original_aspect_ratio=decrease", "-f", "image2pipe",
                        "-c:v", "png", "-"], capture_output=True)
    return Image.open(io.BytesIO(r.stdout)).convert("RGB") if r.stdout else None

def label(t, exact):
    m, s = divmod(round(t, 2) if exact else int(t * 10 + 0.001) / 10, 60)
    return f"{int(m):02d}:{s:05.2f}" if exact else f"{int(m):02d}:{s:04.1f}"

def main():
    a = argparse.ArgumentParser()
    a.add_argument("source"); a.add_argument("out")
    a.add_argument("--start", type=float); a.add_argument("--end", type=float); a.add_argument("--fps", type=float)
    a = a.parse_args()
    src, out = Path(a.source).resolve(), Path(a.out).resolve()
    root = src if src.is_dir() else src.parent.parent  # keeps the card name, so two clips with the same name never clash
    if src.is_dir() and (out == src or src in out.parents):
        sys.exit("Keep the sheets outside the shoot folder.")
    clips = [src] if src.is_file() else sorted(
        p for p in src.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO and not p.name.startswith(".")
        and p.relative_to(src).parts[0] != "Media")
    if src.is_dir() and (src / "Media").exists(): print("Note: skipped the Media folder that is already there")
    out.mkdir(parents=True, exist_ok=True)
    try: font = ImageFont.load_default(size=22)
    except TypeError: font = ImageFont.load_default()
    index, failed, used = [], 0, set()
    for clip in clips:
        rel = str(clip.relative_to(root))
        try:
            dur, fps = probe(clip)
            start, end = a.start or 0.0, min(a.end if a.end is not None else dur, dur)
            gap = 1 / a.fps if a.fps else gap_for(dur)
            last = max(0.0, dur - 1.5 / fps)
            times, t = [], start
            while t < min(end, last + 0.001): times.append(round(t, 3)); t += gap
            if end >= dur and (not times or last - times[-1] > 0.05): times.append(round(last, 3))
            with ThreadPoolExecutor(4) as ex:
                frames = [(t, f) for t, f in zip(times, ex.map(lambda x: grab(clip, x), times))]
            missing = [t for t, f in frames if f is None]
            frames = [(t, f) for t, f in frames if f is not None]
            if not frames: raise RuntimeError("no frames could be read")
            w, h = frames[0][1].size
            cols = 4 if w >= h else 6
            cw = 1600 // cols; ch = round(cw * h / w)
            stem = re.sub(r"[^A-Za-z0-9._-]+", "_", rel) + (f"_{start:g}-{end:g}s" if a.fps else "")
            while stem.lower() in used: stem += "_b"
            used.add(stem.lower()); sheets = []
            for i in range(0, len(frames), 12):
                part = frames[i:i + 12]
                sheet = Image.new("RGB", (cw * cols, 34 + (ch + 30) * -(-len(part) // cols)), "black")
                d = ImageDraw.Draw(sheet)
                d.text((8, 5), f"{rel}   sheet {i // 12 + 1} of {-(-len(frames) // 12)}", fill="white", font=font)
                for k, (t, f) in enumerate(part):
                    x, y = (k % cols) * cw, 34 + (k // cols) * (ch + 30)
                    d.text((x + 6, y + 2), label(t, bool(a.fps)), fill="yellow", font=font)
                    sheet.paste(f.resize((cw - 4, ch)), (x, y + 28))
                p = out / f"{stem}_{i // 12 + 1:03d}.jpg"
                sheet.save(p, quality=88); sheets.append(str(p))
            index.append(dict(clip=rel, seconds=round(dur, 2), gap=gap, frames=len(frames), missing=missing, sheets=sheets))
            print(f"{rel}: {dur:.1f}s, every {gap:g}s, {len(frames)} frames, {len(sheets)} sheets" + (f", MISSING {missing}" if missing else ""))
        except Exception as e:
            failed += 1; index.append(dict(clip=rel, error=str(e))); print(f"{rel}: FAILED, {e}")
    name = "index.json" if src.is_dir() else f"index-{stem}.json" if clips and index and "sheets" in index[-1] else "index-failed.json"
    (out / name).write_text(json.dumps(index, indent=1))
    sys.exit(1 if failed else 0)

main()
