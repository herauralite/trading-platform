#!/usr/bin/env bash
set -euo pipefail
d=docs/previews/tris-visual-engine
file=docs/previews/TaliTrade-2.1-Refined.html
tmp=$(mktemp -d)
trap 'rm -f "$tmp/base.html" "$tmp/source.html" "$tmp/candidate.html"; rmdir "$tmp"' EXIT
git show bcf62c83586a7df764be5966cc8bae6b9671529e:$file > "$tmp/base.html"
git show 60d0a71126d55562b6ec4d7ff9d2b9ef0ba083b9:$file > "$tmp/source.html"
cmp "$file" "$tmp/source.html"
node --test "$d"/*.test.cjs
python "$d/build-preview.py" "$tmp/base.html" "$tmp/candidate.html"
python "$d/test-browser.py" "$tmp/candidate.html"
python "$d/compare.py" "$tmp/source.html" "$tmp/candidate.html"
