#!/bin/bash
# Installs what Jellivo needs on a Mac, into this folder.
cd "$(dirname "$0")" || exit 1
export PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
uv sync --no-dev && /bin/bash assistant/mac/app.sh build || { echo; echo "Setup did not finish. The lines above say why."; exit 1; }
echo
echo 'Ready. Double-click "Start.command" to begin.'
