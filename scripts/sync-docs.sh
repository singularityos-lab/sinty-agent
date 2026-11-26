#!/bin/sh
set -eu
[ $# -eq 1 ] || { echo "usage: $0 WEBSITE_SOURCE" >&2; exit 2; }
docs=$(cd "$1/src/content/docs/docs" && pwd)
root=$(cd "$(dirname "$0")/.." && pwd)
rm -rf "$root/data/docs"
mkdir -p "$root/data/docs"
cd "$docs"
find . -type f \( -name '*.md' -o -name '*.mdx' \) | while read -r f; do
	mkdir -p "$root/data/docs/$(dirname "$f")"
	cp "$f" "$root/data/docs/$f"
done
