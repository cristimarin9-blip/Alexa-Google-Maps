#!/usr/bin/env bash
# Builds dist/alexa-google-maps.zip, ready to upload to AWS Lambda.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p dist
rm -f dist/alexa-google-maps.zip
python3 - <<'PY'
import zipfile, pathlib
with zipfile.ZipFile("dist/alexa-google-maps.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(pathlib.Path("lambda").glob("*.py")):
        z.write(f, f.name)
print("Built dist/alexa-google-maps.zip")
PY
