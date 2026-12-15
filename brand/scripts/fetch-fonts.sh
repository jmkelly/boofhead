#!/bin/sh
# Fetch the two families the assets are drawn from. Archivo is instanced to the
# weights used by the wordmark; Plex Mono is the machine-data face. The
# generated SVG files carry paths, so this is only needed to rebuild them.
set -e
mkdir -p "$(dirname "$0")/fonts"
cd "$(dirname "$0")/fonts"

curl -sSL -o ArchivoVar.ttf "https://raw.githubusercontent.com/google/fonts/main/ofl/archivo/Archivo%5Bwdth%2Cwght%5D.ttf"
curl -sSL -o IBMPlexMono-Regular.ttf "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-Regular.ttf"
curl -sSL -o IBMPlexMono-Medium.ttf "https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-Medium.ttf"

python3 - <<'PY'
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
for name, wght, wdth in [("Archivo-Display.ttf", 800, 112), ("Archivo-Bold.ttf", 700, 100),
                         ("Archivo-Medium.ttf", 500, 100), ("Archivo-Regular.ttf", 400, 100)]:
    font = TTFont("ArchivoVar.ttf")
    instantiateVariableFont(font, {"wght": wght, "wdth": wdth}, updateFontNames=False)
    font.save(name)
PY
echo "fonts ready"
