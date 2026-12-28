#!/bin/sh
exec python3 -u "$(CDPATH= cd "$(dirname "$0")/.." && pwd)/hook/hook.py"
