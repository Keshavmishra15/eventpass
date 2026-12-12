#!/usr/bin/env bash
# EventPass LOCAL (no AWS needed).  Usage: ./run-local.sh [reset]
cd "$(dirname "$0")"
[ -d venv ] || python3 -m venv venv
[ -f venv/.installed ] || { venv/bin/pip install -r requirements.txt && touch venv/.installed; }
[ "$1" = "reset" ] && rm -f data/local_db.json data/local_users.json && echo "Local data reset."
echo "Open http://localhost:8000  (Ctrl+C to stop)"
exec venv/bin/python -m localdev.run
