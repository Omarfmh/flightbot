#!/bin/bash
set -euo pipefail

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "Este diagnóstico está preparado para macOS."
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "No encuentro Python 3. Instálalo primero desde https://www.python.org/downloads/macos/"
  exit 1
fi

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/flightbot-mac-probe.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT

BASE_URL="https://raw.githubusercontent.com/Omarfmh/flightbot/main/tools/google_flights_probe"

echo "Preparando una prueba local de Google Flights..."
python3 -m venv "$WORK_DIR/venv"
"$WORK_DIR/venv/bin/python" -m pip install --quiet --upgrade pip
"$WORK_DIR/venv/bin/python" -m pip install --quiet playwright

echo "Descargando el navegador WebKit (motor de Safari)..."
"$WORK_DIR/venv/bin/python" -m playwright install webkit

curl -fsSL "$BASE_URL/probe-browser-mac.py" -o "$WORK_DIR/probe-browser-mac.py"

echo
echo "Abriendo Google Flights en una ventana local..."
echo "No introduce ni envía credenciales. No modifica el bot."
echo
"$WORK_DIR/venv/bin/python" "$WORK_DIR/probe-browser-mac.py"
