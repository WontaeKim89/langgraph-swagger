"""``lgs make-app [DIR] [--native]``: write "LangGraph Swagger.app" (macOS) into DIR.

``--native`` (needs swiftc: Xcode or the Command Line Tools) compiles
``macos/Shell.swift``: a real window (WKWebView) with a native folder dialog and
folder drag-and-drop onto the window and the Dock icon. CI builds the release zip
this way and ``install.sh`` downloads it.

Without it the bundle is an AppleScript stay-open applet (Dock icon, working Quit)
that opens the page in a Chrome ``--app`` window; ``install.sh`` falls back to it
when the download fails. Both run ``Contents/Resources/bootstrap.sh``, which
installs uv and this package on first launch and then starts ``lgs app``.
"""

from __future__ import annotations

import argparse
import plistlib
import shutil
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path

NAME = "LangGraph Swagger"
BUNDLE_ID = "io.github.wontaekim89.langgraph-swagger"


def _native(tmp: str, version: str) -> Path:
    files = resources.files("langgraph_swagger").joinpath("macos")
    built = Path(tmp, f"{NAME}.app")
    (built / "Contents" / "MacOS").mkdir(parents=True)
    res = built / "Contents" / "Resources"
    res.mkdir()
    src = Path(tmp, "Shell.swift")
    src.write_text(files.joinpath("Shell.swift").read_text("utf-8"), "utf-8")
    exe = built / "Contents" / "MacOS" / NAME
    slices = []
    for arch in ("arm64", "x86_64"):  # universal: Apple silicon and Intel
        out = Path(tmp, f"shell-{arch}")
        target = f"{arch}-apple-macos12"
        cmd = ["swiftc", "-O", "-swift-version", "5", "-target", target, "-o", str(out), str(src)]
        subprocess.run(cmd, check=True)
        slices.append(str(out))
    subprocess.run(["lipo", "-create", *slices, "-output", str(exe)], check=True)
    boot = res / "bootstrap.sh"
    boot.write_bytes(files.joinpath("bootstrap.sh").read_bytes())
    boot.chmod(0o755)
    (res / "AppIcon.icns").write_bytes(files.joinpath("AppIcon.icns").read_bytes())
    info = {
        "CFBundleExecutable": NAME,
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleName": NAME,
        "CFBundleDisplayName": NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleIconFile": "AppIcon",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        "NSHumanReadableCopyright": "MIT License",
        "LGSNativeShell": True,  # open_window() looks for this
        # folders dropped on the Dock icon (or "Open With") reach application(_:open:)
        "CFBundleDocumentTypes": [{
            "CFBundleTypeName": "Folder",
            "CFBundleTypeRole": "Viewer",
            "LSItemContentTypes": ["public.folder"],
            "LSHandlerRank": "Alternate",
        }],
        # the page is served over plain http on 127.0.0.1
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    }  # fmt: skip
    (built / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    return built


def _applet(tmp: str, version: str) -> Path:
    files = resources.files("langgraph_swagger").joinpath("macos")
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
    return built


def make_app(dest: Path, version: str = "1", native: bool = False) -> Path:
    if sys.platform != "darwin":
        raise SystemExit("lgs make-app needs macOS (osacompile/swiftc, codesign)")
    app = dest / f"{NAME}.app"
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        built = (_native if native else _applet)(tmp, version)
        # sign (ad hoc) after every file is in place, or a downloaded copy is reported
        # as "damaged" instead of "unidentified developer"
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
    p.add_argument("--native", action="store_true", help="native window (needs swiftc)")
    args = p.parse_args(argv)
    app = make_app(Path(args.dest).expanduser(), args.version, args.native)
    print(app)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
