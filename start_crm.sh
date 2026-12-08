#!/bin/sh
# Mac / Linux: run the CRM on this computer.  ./start_crm.sh   (add --lan to share on the network)
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt || exit 1
fi
exec .venv/bin/python run_desktop.py "$@"
