#!/bin/sh
# Regenerate the app icon from icon.svg (macOS: Chrome headless, sips, iconutil).
#   sh assets/icon/build.sh
set -eu
cd "$(dirname "$0")"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
TMP=$(mktemp -d)
printf '<html><body style="margin:0"><img src="file://%s/icon.svg" width=1024 height=1024></body></html>' "$PWD" >"$TMP/r.html"
"$CHROME" --headless=new --hide-scrollbars --default-background-color=00000000 \
	--force-device-scale-factor=1 --window-size=1024,1024 --screenshot="$TMP/1024.png" "file://$TMP/r.html" 2>/dev/null
SET="$TMP/AppIcon.iconset"
mkdir "$SET"
for s in 16 32 128 256 512; do
	sips -z $s $s "$TMP/1024.png" --out "$SET/icon_${s}x${s}.png" >/dev/null
	d=$((s * 2))
	sips -z $d $d "$TMP/1024.png" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$SET" -o ../../src/langgraph_swagger/macos/AppIcon.icns
sips -z 256 256 "$TMP/1024.png" --out icon-256.png >/dev/null
rm -rf "$TMP"
echo "wrote src/langgraph_swagger/macos/AppIcon.icns, assets/icon/icon-256.png"
