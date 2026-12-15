#!/bin/bash
# add a UTF-8 BOM to every .ps1 here that lacks one (Windows PowerShell 5 reads BOM-less files as ANSI)
for f in "$(dirname "$0")"/*.ps1; do head -c3 "$f" | grep -q $'\xef\xbb\xbf' || { printf '\xef\xbb\xbf' | cat - "$f" > "$f.tmp" && mv "$f.tmp" "$f"; echo "bom $f"; }; done
