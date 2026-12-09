#!/bin/sh
# reelcut installer, for a Mac. Run it in Terminal:
#
#   curl -LsSf https://raw.githubusercontent.com/amitzadok/reelcut/main/install.sh | sh
#
# The same line updates reelcut later: the reels, the key and the speech model stay.
#
# Everything goes in one folder, ~/Library/Application Support/reelcut (the "app folder"): uv and the Python it brings,
# reelcut itself, an ffmpeg built with what reelcut needs (subtitles, HDR, voice clean-up), its fonts setting, and the
# speech model. Nothing is installed for the whole computer, no password is asked, and uninstall.sh removes it all.
# Then a small app, reelcut, in ~/Applications: it opens a Terminal window that runs reelcut, and the browser.
#
# For testing: REELCUT_SOURCE installs reelcut from another place (a folder, a .tar.gz), REELCUT_APP moves the app
# folder, REELCUT_SKIP_MODEL=1 leaves the speech model (1.6 GB) for later.
set -eu

REPO="amitzadok/reelcut"
PORT=8765

# The whole script is one function, called on the last line: piped to sh, it is read to the end before anything runs,
# so a cut connection never runs half of it, and no command can read the rest of the script as its input.
main() {

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
note() { printf '  %s\n' "$*"; }
fail() { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

case "$(uname -s)" in
  Darwin) OS=macos; APP="${REELCUT_APP:-$HOME/Library/Application Support/reelcut}" ;;
  Linux)  OS=linux; APP="${REELCUT_APP:-${XDG_DATA_HOME:-$HOME/.local/share}/reelcut}" ;;
  *) fail "reelcut מותקן כרגע רק במק." ;;
esac
case "$(uname -m)" in
  arm64|aarch64) ARCH=arm64 ;;
  x86_64|amd64)  ARCH=amd64 ;;
  *) fail "המחשב הזה ($(uname -m)) לא נתמך." ;;
esac
if [ "$OS" = macos ]; then
  major=$(sw_vers -productVersion | cut -d. -f1)
  [ "$major" -ge 12 ] || fail "צריך macOS 12 או חדש יותר (במחשב הזה $(sw_vers -productVersion))."
fi

# room for Python, the libraries, ffmpeg and the speech model, with some to spare
mkdir -p "$APP"
free_kb=$(df -Pk "$APP" | awk 'NR==2 {print $4}')
[ "${free_kb:-0}" -ge 5000000 ] || fail "אין מספיק מקום בדיסק: צריך לפחות 5 GB פנויים."

BIN="$APP/bin"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$BIN"
chmod 700 "$APP"

sha256() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"; else sha256sum "$1"; fi | awk '{print $1}'; }
# a download with its published checksum: a broken or changed file stops the install
fetch_checked() {  # url sha-url file
  curl -fL --retry 3 --progress-bar -o "$3" "$1" || fail "ההורדה נכשלה: $1. בדקו את החיבור לאינטרנט ונסו שוב."
  want=$(curl -fsSL --retry 3 "$2" | awk '{print $1}') || fail "לא הצלחתי לבדוק את ההורדה: $2"
  [ "$(sha256 "$3")" = "$want" ] || fail "ההורדה של $(basename "$3") פגומה. נסו שוב."
}

# ------------------------------------------------------------------------------------------------ 1. uv
# uv brings Python and installs reelcut with its libraries. It is kept in the app folder, not on the PATH.
say "1/5  מכין את Python"
if [ "$OS" = macos ]; then
  [ "$ARCH" = arm64 ] && TRIPLE=aarch64-apple-darwin || TRIPLE=x86_64-apple-darwin
else
  [ "$ARCH" = arm64 ] && TRIPLE=aarch64-unknown-linux-gnu || TRIPLE=x86_64-unknown-linux-gnu
fi
UV="$BIN/uv"
if [ ! -x "$UV" ]; then
  url="https://github.com/astral-sh/uv/releases/latest/download/uv-$TRIPLE.tar.gz"
  fetch_checked "$url" "$url.sha256" "$TMP/uv.tar.gz"
  tar -xzf "$TMP/uv.tar.gz" -C "$TMP"
  mv "$TMP/uv-$TRIPLE/uv" "$UV"
  chmod +x "$UV"
fi
export UV_TOOL_DIR="$APP/tools" UV_TOOL_BIN_DIR="$BIN" UV_PYTHON_INSTALL_DIR="$APP/python" UV_CACHE_DIR="$APP/cache"
export UV_PYTHON_PREFERENCE=only-managed UV_NO_MODIFY_PATH=1
export PATH="$BIN:$PATH"   # for this run only: reelcut is opened from the app, nothing is added to the PATH for good
"$UV" python install 3.13 || fail "לא הצלחתי להתקין את Python. בדקו את החיבור לאינטרנט ונסו שוב."

# ------------------------------------------------------------------------------------------------ 2. reelcut
# from the newest commit on main, so the app can later tell whether a newer one is out
say "2/5  מתקין את reelcut (בפעם הראשונה זה לוקח כמה דקות)"
COMMIT=""
if [ -n "${REELCUT_SOURCE:-}" ]; then
  case "$REELCUT_SOURCE" in /*) SOURCE="file://$REELCUT_SOURCE" ;; *) SOURCE="$REELCUT_SOURCE" ;; esac
else
  COMMIT=$(curl -fsSL --retry 3 -H "Accept: application/vnd.github.sha" "https://api.github.com/repos/$REPO/commits/main" 2>/dev/null || true)
  case "$COMMIT" in
    *[!0-9a-f]*|"") COMMIT=""; SOURCE="https://github.com/$REPO/archive/refs/heads/main.tar.gz" ;;
    *) SOURCE="https://github.com/$REPO/archive/$COMMIT.tar.gz" ;;
  esac
fi
"$UV" tool install --python 3.13 --force --reinstall-package reelcut "reelcut @ $SOURCE" \
  || fail "ההתקנה של reelcut נכשלה. נסו שוב, ואם זה חוזר, שלחו את מה שכתוב למעלה למי ששלח לכם את reelcut."
REELCUT="$BIN/reelcut"
[ -x "$REELCUT" ] || fail "reelcut לא הותקן כמו שצריך."

# ------------------------------------------------------------------------------------------------ 3. ffmpeg
# a ready build (https://ffmpeg.martin-riedl.de): with libass for subtitles, zimg for HDR footage from the phone,
# and the audio filters. A static build looks for its fonts in a place that does not exist on a Mac: fonts.conf says
# where they are. Kept when it is there already (an update does not download it again).
say "3/5  מוריד את ffmpeg"
for tool in ffmpeg ffprobe; do
  if [ ! -x "$BIN/$tool" ]; then
    # the newest release, by its own address: its checksum sits next to it
    url=$(curl -fsS --retry 3 -o /dev/null -w '%{redirect_url}' "https://ffmpeg.martin-riedl.de/redirect/latest/$OS/$ARCH/release/$tool.zip") \
      && [ -n "$url" ] || fail "לא הצלחתי למצוא את $tool להורדה. בדקו את החיבור לאינטרנט ונסו שוב."
    fetch_checked "$url" "$url.sha256" "$TMP/$tool.zip"
    unzip -o -q "$TMP/$tool.zip" -d "$TMP/$tool"
    mv "$TMP/$tool/$tool" "$BIN/$tool"
    chmod +x "$BIN/$tool"
  else
    note "$tool כבר כאן"
  fi
done
mkdir -p "$APP/fontcache"
cat > "$APP/fonts.conf" <<EOF
<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <!-- the computer's own font rules where it has them (Linux, or Homebrew on a Mac): the same names give the same fonts -->
  <include ignore_missing="yes">/etc/fonts/conf.d</include>
  <include ignore_missing="yes">/opt/homebrew/etc/fonts/conf.d</include>
  <include ignore_missing="yes">/usr/local/etc/fonts/conf.d</include>
  <!-- a font that is not on the computer falls back to a plain sans-serif one with Hebrew, as in the browser -->
  <match target="pattern">
    <test qual="all" name="family" compare="not_eq"><string>sans-serif</string></test>
    <test qual="all" name="family" compare="not_eq"><string>serif</string></test>
    <test qual="all" name="family" compare="not_eq"><string>monospace</string></test>
    <edit name="family" mode="append_last"><string>sans-serif</string></edit>
  </match>
  <alias>
    <family>sans-serif</family>
    <prefer><family>Arial</family><family>Helvetica</family><family>Arial Hebrew</family><family>DejaVu Sans</family></prefer>
  </alias>
  <dir>/System/Library/Fonts</dir>
  <dir>/Library/Fonts</dir>
  <dir>~/Library/Fonts</dir>
  <dir>/usr/share/fonts</dir>
  <dir>/usr/local/share/fonts</dir>
  <dir>~/.local/share/fonts</dir>
  <cachedir>$APP/fontcache</cachedir>
</fontconfig>
EOF

# from here on reelcut runs as an installed one: its own ffmpeg, fonts and model folder, the reels in Movies
: > "$APP/installed"
if [ -n "$COMMIT" ]; then printf '%s\n' "$COMMIT" > "$APP/version"; else rm -f "$APP/version"; fi

# ------------------------------------------------------------------------------------------------ 4. check, model
say "4/5  בודק שהכול עובד, ומוריד את מודל התמלול"
if [ "${REELCUT_SKIP_MODEL:-}" = 1 ]; then
  "$REELCUT" setup --skip-model || fail "הבדיקה נכשלה. מה שכתוב למעלה אומר מה חסר."
else
  note "המודל שוקל בערך 1.6 GB, ויורד רק בפעם הראשונה."
  "$REELCUT" setup || fail "הבדיקה נכשלה. מה שכתוב למעלה אומר מה חסר."
fi

# ------------------------------------------------------------------------------------------------ 5. the app
# reelcut.app in ~/Applications: when reelcut runs already it shows it in the browser, else it opens a Terminal
# window that runs it (closing the window stops it). Built here with osacompile, so macOS does not hold it back as
# something downloaded.
say "5/5  יוצר את האפליקציה reelcut"
LAUNCH="$APP/reelcut.command"
cat > "$LAUNCH" <<EOF
#!/bin/sh
# opened by reelcut.app in a Terminal window: reelcut runs while the window is open
clear
printf '\n  reelcut פועל. הדפדפן ייפתח בעוד רגע.\n  כדי לעצור את reelcut, סוגרים את החלון הזה.\n\n'
export REELCUT_APP="$APP"
exec "$REELCUT" web --port $PORT
EOF
chmod +x "$LAUNCH"
if [ "$OS" = macos ]; then
  mkdir -p "$HOME/Applications"
  rm -rf "$HOME/Applications/reelcut.app"
  osacompile -o "$HOME/Applications/reelcut.app" -e "
try
  do shell script \"curl -sf -o /dev/null -m 2 http://127.0.0.1:$PORT/api/about\"
  open location \"http://127.0.0.1:$PORT\"
on error
  do shell script \"open -a Terminal \" & quoted form of \"$LAUNCH\"
end try" || fail "לא הצלחתי ליצור את האפליקציה."
  WHERE="בתיקייה Applications שבתיקיית הבית שלכם (Finder > Go > Home > Applications)"
else
  WHERE="$LAUNCH"
fi

say "✓ reelcut מותקן."
note "פותחים אותו מהאפליקציה reelcut $WHERE."
note "אפשר לגרור אותה ל-Dock, כדי שתהיה תמיד בהישג יד."
note "בפתיחה הראשונה מדביקים מפתח Claude. המדריך מסביר איך משיגים אחד:"
note "https://github.com/$REPO/blob/main/GUIDE.md"
printf '\n'
}

main "$@" </dev/null
