#!/bin/sh
set -eu
cd "$(dirname "$0")"

mkdir -p out
result=$(mktemp out/tutorial.json.XXXXXX)
trap 'rm -f "$result" "$result.input"' EXIT
scenario=examples/tutorial.json
if [ -f /mnt/d/SteamLibrary/steamapps/appmanifest_960090.acf ] && [ -f out/reference-58.1.json ] && [ -f out/combat-58.1.json ]; then
    .venv/bin/python tools/tutorial.py > "$result.input"
    scenario="$result.input"
else
    printf '%s\n' 'Using the bundled Dark Castle snapshot. Local map checks and combat data were not refreshed.'
fi
tools/cargo.sh run --release --locked -- "$scenario" --width 8 --cp-sat .venv/bin/python > "$result"
.venv/bin/python tools/report.py "$result" out/tutorial.html
mv "$result" out/tutorial.json
printf 'Open %s/out/tutorial.html\n' "$PWD"
if command -v wslpath >/dev/null; then
    wslpath -w "$PWD/out/tutorial.html"
fi
