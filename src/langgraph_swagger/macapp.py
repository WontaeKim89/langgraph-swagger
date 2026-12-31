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
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path

NAME = "LangGraph Swagger"
OLD_NAME = "LangGraphSwagger"  # the name in v1.5.5-v1.5.6; migrate() replaces it
BUNDLE_ID = "io.github.wontaekim89.langgraph-swagger"
APP_DIRS = (Path.home() / "Applications", Path("/Applications"))
RELEASE = "https://github.com/WontaeKim89/langgraph-swagger/releases/latest/download/"
# the second asset name is the v1.5.5-v1.5.6 one; every release ships both
ZIPS = ("LangGraph-Swagger-macOS.zip", "LangGraphSwagger-macOS.zip")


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
        # lgs://open?repo=…&ref=… links (map comments) open in this app
        "CFBundleURLTypes": [
            {"CFBundleURLName": "LangGraph Swagger link", "CFBundleURLSchemes": ["lgs"]}
        ],
        # the page is served over plain http on 127.0.0.1
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        # voice input in the chat (Shell.swift Voice); without these two macOS ends the app when it asks
        "NSMicrophoneUsageDescription": "채팅에 말로 질문을 입력할 때 마이크를 씁니다. 소리는 이 Mac 안에서만 글로 바꾸고, 보내거나 저장하지 않습니다.",
        "NSSpeechRecognitionUsageDescription": "말한 내용을 채팅 입력칸의 글로 바꿉니다. 이 Mac 안에서만 처리합니다.",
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


# --------------------------------------------------------------------------- rename
def _ours(app: Path) -> bool:
    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False
    return info.get("CFBundleIdentifier") == BUNDLE_ID


def _download(dest: Path) -> Path | None:
    """The release app, saved as dest/NAME.app (curl sets no quarantine and trusts the OS
    certificate store, so a company proxy's CA works)."""
    with tempfile.TemporaryDirectory() as tmp:
        for name in ZIPS:
            try:
                url = RELEASE + name
                subprocess.run(["curl", "-fsSL", url, "-o", f"{tmp}/app.zip"], check=True)
                subprocess.run(["ditto", "-x", "-k", f"{tmp}/app.zip", f"{tmp}/x"], check=True)
            except (OSError, subprocess.CalledProcessError):
                continue
            for found in Path(tmp, "x").glob("*.app"):
                if _ours(found):
                    shutil.move(str(found), dest / f"{NAME}.app")
                    return dest / f"{NAME}.app"
    return None


def _renamed_copy(old: Path) -> Path:
    """Offline fallback: the old bundle under the new name (its own menus keep the old
    name until the next update)."""
    app = old.with_name(f"{NAME}.app")
    shutil.copytree(old, app, symlinks=True)
    plist = str(app / "Contents" / "Info.plist")
    for key in ("CFBundleName", "CFBundleDisplayName"):
        subprocess.run(["plutil", "-replace", key, "-string", NAME, plist], check=True)
    subprocess.run(["codesign", "--force", "--deep", "-s", "-", str(app)], capture_output=True)
    return app


def _fix_dock(old: Path, new: Path) -> None:
    """Point a Dock item for the old bundle at the new one."""
    out = subprocess.run(["defaults", "export", "com.apple.dock", "-"], capture_output=True)
    if out.returncode or old.name.replace(" ", "%20").encode() not in out.stdout:
        return
    dock = plistlib.loads(out.stdout)
    old_url, new_url = old.as_uri() + "/", new.as_uri() + "/"
    tiles, seen = [], False
    for tile in dock.get("persistent-apps", []):
        url = tile.get("tile-data", {}).get("file-data", {}).get("_CFURLString")
        if url in (old_url, new_url):
            if seen:  # one tile for the app, where the first one was
                continue
            seen = True
            # a fresh tile: the old one's bookmark still resolves to the old path
            tile = {"tile-type": "file-tile", "tile-data": {
                "file-data": {"_CFURLString": new_url, "_CFURLStringType": 15},
                "file-label": NAME,
                "bundle-identifier": BUNDLE_ID,
            }}  # fmt: skip
        tiles.append(tile)
    dock["persistent-apps"] = tiles
    xml = plistlib.dumps(dock)
    subprocess.run(["defaults", "import", "com.apple.dock", "-"], input=xml, check=True)
    subprocess.run(["killall", "Dock"], capture_output=True)


def migrate(new: Path | None = None) -> Path | None:
    """Replace "LangGraphSwagger.app" (v1.5.5-v1.5.6) by NAME.app: get the new bundle
    next to the old one (release download, else a renamed copy) unless one is installed,
    quit the old app if it runs (reopening the new one), delete the old bundle (only if its
    bundle id is ours) and move its Dock item. App data (recents, settings) is in
    ~/Library/Application Support/langgraph-swagger, whose name never changed."""
    olds = [d / f"{OLD_NAME}.app" for d in APP_DIRS if _ours(d / f"{OLD_NAME}.app")]
    if not olds:
        return None
    if new is None:
        new = next((d / f"{NAME}.app" for d in APP_DIRS if _ours(d / f"{NAME}.app")), None)
    if new is None:
        new = _download(olds[0].parent) or _renamed_copy(olds[0])
    pattern = f"{OLD_NAME}.app/Contents/MacOS/"
    running = subprocess.run(["pgrep", "-f", pattern], capture_output=True).returncode == 0
    if running:
        # SIGTERM skips the shell's applicationWillTerminate, so the server keeps running
        # and the new window attaches to it
        subprocess.run(["pkill", "-f", pattern], capture_output=True)
    for old in olds:
        try:
            shutil.rmtree(old)
        except OSError:
            continue
        subprocess.run(["/System/Library/Frameworks/CoreServices.framework/Frameworks/"
                        "LaunchServices.framework/Support/lsregister", "-u", str(old)],
                       capture_output=True)  # fmt: skip
        _fix_dock(old, new)
    if running and not os.environ.get("LGS_NO_LAUNCH"):
        subprocess.run(["open", str(new)])
    return new


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="lgs make-app", description=__doc__.split("\n\n")[0])
    p.add_argument("dest", nargs="?", default=str(Path.home() / "Applications"))
    p.add_argument("--version", default="1", help="CFBundleShortVersionString")
    p.add_argument("--native", action="store_true", help="native window (needs swiftc)")
    p.add_argument("--migrate", metavar="APP", help=argparse.SUPPRESS)  # install.sh
    args = p.parse_args(argv)
    if args.migrate:
        migrate(Path(args.migrate))
        return 0
    app = make_app(Path(args.dest).expanduser(), args.version, args.native)
    print(app)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
