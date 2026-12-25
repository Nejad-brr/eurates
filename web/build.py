"""Build the online demo: one static page that runs the desk app in the visitor's browser.

    python web/build.py        # writes web/dist/index.html
    python -m http.server --directory web/dist 8765 --bind 127.0.0.1

No server and no key. The page carries the app and the engine; Python itself (stlite, i.e.
Streamlit on Pyodide) comes from a CDN, pinned below. Only files listed by git are packed, so
nothing from data/private/ can end up online.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STLITE = "https://cdn.jsdelivr.net/npm/@stlite/browser@1.16.0/build"
PACKED = ("app/desk_app.py", "app/desk", "eurates")
REQUIREMENTS = ["numpy", "scipy", "pandas", "altair"]


def packed_files() -> dict[str, str]:
    names = subprocess.run(["git", "ls-files", "-z", *PACKED], cwd=ROOT, check=True,
                           capture_output=True, text=True).stdout.split("\0")
    return {n: (ROOT / n).read_text(encoding="utf-8") for n in names if n}


def page(files: dict[str, str]) -> str:
    options = {
        "entrypoint": "app/desk_app.py", "files": files, "requirements": REQUIREMENTS,
        "streamlitConfig": {"client.toolbarMode": "viewer", "browser.gatherUsageStats": False},
    }
    template = (Path(__file__).with_name("template.html")).read_text(encoding="utf-8")
    # "</" would close the script tag from inside a string
    return (template.replace("@@STLITE@@", STLITE)
            .replace("@@OPTIONS@@", json.dumps(options).replace("</", "<\\/")))


if __name__ == "__main__":
    out = ROOT / "web" / "dist"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(page(packed_files()), encoding="utf-8")
    (out / ".nojekyll").touch()   # GitHub Pages: serve the file as it is
    print(f"{out / 'index.html'}: {(out / 'index.html').stat().st_size / 1024:.0f} kB")
