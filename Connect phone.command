#!/bin/bash
cd "$(dirname "$0")" || exit 1
export PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
if ! command -v tailscale >/dev/null && [ ! -d /Applications/Tailscale.app ]; then
  echo "Install Tailscale from the page that opens now, sign in, and then double-click this again."
  open https://tailscale.com/download/mac
  exit 1
fi
uv run --no-dev python -m assistant.connect_phone
