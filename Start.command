#!/bin/bash
cd "$(dirname "$0")" || exit 1
export PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
[ -d Jellivo.app ] || /bin/bash Setup.command || exit 1
uv sync --no-dev --quiet || { echo; echo "Jellivo could not start. The lines above say why."; exit 1; }
open Jellivo.app
