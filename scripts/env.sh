# shellcheck shell=bash
# Sourced by the shell scripts: finds the Lean toolchain, the Python interpreter and SoPlex.
# Override with PY=... and SOPLEX=... . `scripts/setup_ubuntu.sh` installs the defaults below.
# shellcheck disable=SC1091
[ -f "$HOME/.elan/env" ] && . "$HOME/.elan/env"
if [ -z "${PY:-}" ]; then
  if [ -x "$HOME/venvs/search/bin/python" ]; then PY=$HOME/venvs/search/bin/python; else PY=python3; fi
fi
if [ -z "${SOPLEX:-}" ]; then
  if [ -x "$HOME/opt/soplex/bin/soplex" ]; then SOPLEX=$HOME/opt/soplex/bin/soplex; else SOPLEX=soplex; fi
fi
export PY SOPLEX
