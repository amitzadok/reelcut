#!/bin/sh
# Removes reelcut from this Mac: the app folder (Python, reelcut, ffmpeg, the speech model, the Claude key) and the
# reelcut app. The reels stay, in Movies/reelcut, unless asked to go too:
#
#   curl -LsSf https://raw.githubusercontent.com/amitzadok/reelcut/main/uninstall.sh | sh
#   curl -LsSf https://raw.githubusercontent.com/amitzadok/reelcut/main/uninstall.sh | sh -s -- --reels
#
# The key keeps working in the Console until it is revoked there (API keys).
set -eu

main() {
  case "$(uname -s)" in
    Darwin) APP="${REELCUT_APP:-$HOME/Library/Application Support/reelcut}" ;;
    *)      APP="${REELCUT_APP:-${XDG_DATA_HOME:-$HOME/.local/share}/reelcut}" ;;
  esac
  REELS="$HOME/Movies/reelcut"

  # a running reelcut holds its files: stop it first
  pkill -f "$APP/bin/reelcut" 2>/dev/null || true
  pkill -f "$APP/tools/reelcut" 2>/dev/null || true

  [ -d "$APP" ] && rm -rf "$APP" && printf '  ✓ הוסרה התיקייה של reelcut (%s)\n' "$APP"
  [ -d "$HOME/Applications/reelcut.app" ] && rm -rf "$HOME/Applications/reelcut.app" && printf '  ✓ הוסרה האפליקציה reelcut\n'

  if [ "${1:-}" = "--reels" ]; then
    [ -d "$REELS" ] && rm -rf "$REELS" && printf '  ✓ נמחקו הרילים (%s)\n' "$REELS"
  elif [ -d "$REELS" ]; then
    printf '  הרילים נשארו ב-%s. אם לא צריך אותם, אפשר למחוק את התיקייה.\n' "$REELS"
  fi
  printf '\nreelcut הוסר. את מפתח ה-Claude אפשר לבטל ב-Console, בעמוד API keys.\n'
}

main "$@" </dev/null
