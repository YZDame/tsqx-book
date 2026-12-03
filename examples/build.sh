#!/bin/sh
# Regenerate the source figures, theme gallery, and handbook PDF.
set -eu
cd "$(dirname "$0")"
builder=../scripts/build_tsqx.py
python3 "$builder" figures/fig*.tsqx figures/theme_demo.tsqx --theme classic --scale standard --standalone
for theme in classic print flexoki colormath slides; do
    output=$(mktemp -d)
    if python3 "$builder" figures/theme_demo.tsqx --theme "$theme" --scale compact --standalone --output-dir "$output"; then
        mv "$output/theme_demo.pdf" "figures/theme_demo_$theme.pdf"
        rm "$output/theme_demo.asy"
        rmdir "$output"
    else
        printf 'Theme gallery build failed; see %s\n' "$output" >&2
        exit 1
    fi
done
tsqx -p -s 5.5cm < figures/demo.txt > figures/demo.asy
asy -f pdf -o figures/demo figures/demo.asy
latexmk -pdfxe tsqx_example.tex
