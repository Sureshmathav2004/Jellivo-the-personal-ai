#!/bin/bash
cd "$(dirname "$0")" || exit 1
export PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
uv run --no-dev python -m assistant.connect_ai "$@"
