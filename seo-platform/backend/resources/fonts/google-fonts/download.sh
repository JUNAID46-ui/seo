#!/usr/bin/env bash
# Download the Google Fonts families the Design Engine's extra 8 font
# pairings need (SIL OFL 1.1 — free for commercial use, even in a
# product you sell). Run from the repo root:
#   bash backend/resources/fonts/google-fonts/download.sh
# Files land in backend/resources/fonts/google-fonts/<family>/.
# Variable-font families (Montserrat, Open Sans, Vollkorn) are served
# as variable files upstream; Dompdf needs static weights, so the
# script prefers static files where they exist and prints a note
# otherwise. See README.md in this folder.
set -euo pipefail
OUT="backend/resources/fonts/google-fonts"
BASE="https://raw.githubusercontent.com/google/fonts/main/ofl"

fetch() { # fetch <family-dir> <file> <dest-name>
  mkdir -p "$OUT/$1"
  curl -fsSL "$BASE/$1/$2" -o "$OUT/$1/$3" && echo "ok   $1/$3" || echo "MISS $1/$2 (check the family folder on github.com/google/fonts)"
}

# Static TTFs (regular + bold) — exist as static files upstream.
fetch roboto "Roboto-Regular.ttf" "Roboto-Regular.ttf"
fetch roboto "Roboto-Bold.ttf" "Roboto-Bold.ttf"
fetch lato "Lato-Regular.ttf" "Lato-Regular.ttf"
fetch lato "Lato-Bold.ttf" "Lato-Bold.ttf"
fetch ubuntu "Ubuntu-Regular.ttf" "Ubuntu-Regular.ttf"
fetch ubuntu "Ubuntu-Bold.ttf" "Ubuntu-Bold.ttf"

# Variable fonts upstream — downloaded as-is; split into static weights
# with fonttools (pip install fonttools brotli) if Dompdf needs them.
fetch montserrat "Montserrat%5Bwght%5D.ttf" "Montserrat-Variable.ttf"
fetch opensans "OpenSans%5Bwdth%2Cwght%5D.ttf" "OpenSans-Variable.ttf"
fetch vollkorn "Vollkorn%5Bwght%5D.ttf" "Vollkorn-Variable.ttf"
fetch vollkorn "Vollkorn-Italic%5Bwght%5D.ttf" "Vollkorn-Italic-Variable.ttf"

echo
echo "Done. All families are SIL OFL 1.1 — keep each family's OFL.txt."
echo "Register the families in DocumentOptions::FONT_FILES, then rebuild."
