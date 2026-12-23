#!/usr/bin/env python3
"""Get the free tools this skill needs. Needs only Python 3.9 or newer.

setup.py            check only, installs nothing
setup.py --install  put the tools in a private folder (.organize-shoot in the home folder)
"""
import json, os, subprocess, sys, time
from pathlib import Path

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"): stream.reconfigure(encoding="utf-8", errors="replace")

HOME = Path.home() / ".organize-shoot"
TOOLS = HOME / "tools.json"
PACKAGES = ["pillow", "pillow-heif", "openpyxl", "imageio-ffmpeg==0.6.0"]
CHECK = "import PIL, pillow_heif, openpyxl"
# Always this FFmpeg (7.1), not one already on the computer: 7.0 cannot open many Sony clips.
FIND = "import imageio_ffmpeg, json; print(json.dumps(imageio_ffmpeg.get_ffmpeg_exe()))"


def works(*cmd, says=b""):
    try:
        r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        return r.returncode == 0 and r.stdout.startswith(says)
    except (OSError, subprocess.SubprocessError):
        return False


def ready():
    """Return the saved tools if all of them still run."""
    try:
        t = json.loads(TOOLS.read_text(encoding="utf-8"))
        ok = works(t["python"], "-c", CHECK) and "imageio_ffmpeg" in t["ffmpeg"] and works(t["ffmpeg"], "-version", says=b"ffmpeg version")
        return t if ok else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def install():
    HOME.mkdir(exist_ok=True)
    env = HOME / "python"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python3")
    if not works(str(python), "-m", "pip", "--version"):
        if env.exists(): os.rename(env, HOME / f"python-old-{int(time.time())}")
        subprocess.run([sys.executable, "-m", "venv", str(env)], check=True)
    subprocess.run([str(python), "-m", "pip", "install", "-q", "--disable-pip-version-check", *PACKAGES], check=True)
    out = subprocess.run([str(python), "-W", "ignore", "-c", FIND], check=True, stdout=subprocess.PIPE, text=True).stdout
    TOOLS.write_text(json.dumps(dict(python=str(python), ffmpeg=json.loads(out)), indent=1), encoding="utf-8")


def main():
    if sys.version_info < (3, 9):
        sys.exit("STOP: this needs Python 3.9 or newer. This one is " + sys.version.split()[0])
    tools = ready()
    if not tools and "--install" in sys.argv:
        try:
            install()
        except (OSError, ValueError, subprocess.CalledProcessError) as e:
            sys.exit(f"STOP: the setup did not finish. Check the internet connection and try again.\n{e}")
        tools = ready()
    if not tools:
        print(f"NOT READY. Ask the owner, then run this again with --install. It downloads FFmpeg and a few small Python add-ons into {HOME}. Nothing else on the computer changes.")
        sys.exit(1)
    print("READY. Run the other scripts with this Python:")
    print(tools["python"])


main()
