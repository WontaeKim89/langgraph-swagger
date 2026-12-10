"""``lgs make-app [DIR]``: write "LangGraph Swagger.app" (macOS) into DIR.

The bundle is an AppleScript stay-open applet (so it has a Dock icon and a
working Quit) around ``Contents/Resources/bootstrap.sh``, which installs uv and
this package on first launch and then runs ``lgs app``. CI builds the release
zip with it; ``install.sh`` builds one locally (a bundle made on the machine is
not quarantined, so Gatekeeper never asks).
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path

NAME = "LangGraph Swagger"
BUNDLE_ID = "io.github.wontaekim89.langgraph-swagger"


def make_app(dest: Path, version: str = "1") -> Path:
    if sys.platform != "darwin":
        raise SystemExit("lgs make-app needs macOS (osacompile, codesign)")
    files = resources.files("langgraph_swagger").joinpath("macos")
    app = dest / f"{NAME}.app"
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp, "launcher.applescript")
        script.write_text(files.joinpath("launcher.applescript").read_text("utf-8"), "utf-8")
        built = Path(tmp, f"{NAME}.app")
        subprocess.run(["osacompile", "-s", "-o", str(built), str(script)], check=True)
        res = built / "Contents" / "Resources"
        boot = res / "bootstrap.sh"
        boot.write_bytes(files.joinpath("bootstrap.sh").read_bytes())
        boot.chmod(0o755)
        (res / "applet.icns").write_bytes(files.joinpath("AppIcon.icns").read_bytes())
        # newer osacompile also writes the stock script icon into Assets.car, which wins
        # over applet.icns while CFBundleIconName names it: drop both
        (res / "Assets.car").unlink(missing_ok=True)
        plist = str(built / "Contents" / "Info.plist")
        subprocess.run(["plutil", "-remove", "CFBundleIconName", plist], capture_output=True)
        for key, value in {
            "CFBundleIdentifier": BUNDLE_ID,
            "CFBundleName": NAME,
            "CFBundleDisplayName": NAME,
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "NSHumanReadableCopyright": "MIT License",
        }.items():
            subprocess.run(["plutil", "-replace", key, "-string", value, plist], check=True)
        # files changed after osacompile signed it: sign again (ad hoc), or a downloaded
        # copy is reported as "damaged" instead of "unidentified developer"
        sign = ["codesign", "--force", "--deep", "-s", "-", str(built)]
        subprocess.run(sign, check=True, capture_output=True)
        if app.exists():
            shutil.rmtree(app)
        shutil.move(str(built), app)
    # first launch need not upgrade what was just installed
    stamp = Path.home() / "Library/Application Support/langgraph-swagger/last-upgrade"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.touch()
    return app


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="lgs make-app", description=__doc__.split("\n\n")[0])
    p.add_argument("dest", nargs="?", default=str(Path.home() / "Applications"))
    p.add_argument("--version", default="1", help="CFBundleShortVersionString")
    args = p.parse_args(argv)
    app = make_app(Path(args.dest).expanduser(), args.version)
    print(app)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
