#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8

echo "Starting HKDSE Maths Dashboard and PDF Engine..."
echo "(Please wait 2-5 seconds; your browser will open automatically)"
echo

if command -v uv >/dev/null 2>&1; then
  exec uv run --with pymupdf python3 "HKDSE_PDF_讲义生成器.py" "$@"
elif command -v python3 >/dev/null 2>&1; then
  exec python3 "HKDSE_PDF_讲义生成器.py" "$@"
else
  echo "[ERROR] Please install uv or Python 3 (with pymupdf: pip install -r requirements-local.txt)."
  exit 1
fi
