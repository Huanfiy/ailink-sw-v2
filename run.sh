#!/usr/bin/env bash
# The parser uses only the standard library, even on a fresh checkout.
set -euo pipefail
export AILINK_CALLER="$PWD" PYTHONDONTWRITEBYTECODE=1
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

python=.venv/bin/python
[[ -x $python && -x .venv/bin/pip ]] || python=python3
exec "$python" -m tools.cli "$@"
