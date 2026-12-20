#!/bin/sh
# HexaCAN arayüzü (Linux / macOS): adaptörü (ilk FTDI seri port) bulur, tarayıcıyı açar. Kapatmak için Ctrl+C.
cd "$(dirname "$0")" || exit 1
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
exec "$PY" arayuz/sunucu.py "$@"
