#!/bin/bash
# Makes and runs Jellivo.app. macOS gives its permissions to an app, and with this they belong to Jellivo and not to the Terminal.
cd "$(dirname "$0")/../.." || exit 1
app="$PWD/Jellivo.app"
data="${PERSONAL_AI_DATA:-$PWD/data}"

case "$1" in
build)
  rm -rf "$app"
  osacompile -s -o "$app" - <<'SCRIPT' || exit 1
on begin()
	set folder_ to POSIX path of ((path to me as text) & "::")
	do shell script "/bin/bash " & quoted form of (folder_ & "assistant/mac/app.sh") & " run"
end begin

on run
	begin()
end run

on reopen
	begin()
end reopen

on idle
	try
		do shell script "pgrep -f " & quoted form of (POSIX path of ((path to me as text) & "::") & ".venv/bin/python hidden.pyw")
	on error
		quit
	end try
	return 5
end idle

on quit
	try
		do shell script "/bin/bash " & quoted form of (POSIX path of ((path to me as text) & "::") & "assistant/mac/app.sh") & " stop"
	end try
	continue quit
end quit
SCRIPT
  info="$app/Contents/Info.plist"
  set_() { plutil -replace "$1" "$2" "$3" "$info"; }
  set_ CFBundleIdentifier -string com.jellivo.app
  set_ CFBundleName -string Jellivo
  set_ LSUIElement -bool YES
  set_ NSMicrophoneUsageDescription -string "Jellivo listens for its name and to what you ask it."
  set_ NSAppleEventsUsageDescription -string "Jellivo changes the volume, writes notes and looks into the Finder when you ask for it."
  sips -s format icns -z 512 512 web/icon.png --out "$app/Contents/Resources/applet.icns" >/dev/null 2>&1
  chmod a-w "$app/Contents/Resources/Scripts/main.scpt"
  codesign --force --deep --sign - "$app" 2>/dev/null
  ;;
run)
  # An app gets a short PATH. Claude, Codex and others are where your own Terminal finds them.
  found="$("${SHELL:-/bin/zsh}" -lic 'printf "\nPATH=%s\n" "$PATH"' 2>/dev/null </dev/null | sed -n 's/^PATH=//p' | tail -1)"
  export PATH="${found:-$PATH}:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
  export LC_CTYPE="${LC_CTYPE:-UTF-8}"
  [ -e "$data/.no-window" ] && rm "$data/.no-window" && window=--no-window
  nohup "$PWD/.venv/bin/python" hidden.pyw $window >/dev/null 2>&1 </dev/null &
  ;;
stop)
  pkill -f "$PWD/.venv/bin/python hidden.pyw"
  pkill -f "user-data-dir=$data/window"
  ;;
at-sign-in)
  mkdir -p "$data" && touch "$data/.no-window"
  open -g "$app"
  ;;
esac
