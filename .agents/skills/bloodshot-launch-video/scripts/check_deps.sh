#!/usr/bin/env bash
# Report what this machine still needs to make videos with this skill.
# It downloads, installs and changes nothing; one test frame goes to a temporary folder.
# Exit codes: 0 ready, 1 something required is missing.
set -u
missing=0
row() { printf '%-9s %-22s %s\n' "$1" "$2" "$3"; }
need() { row MISSING "$1" "$2"; printf '%32s run: %s\n' "" "$3"; missing=$((missing + 1)); }
have() { command -v "$1" >/dev/null 2>&1; }

os="$(uname -s)"
case "$os $(uname -m)" in
  "Darwin arm64") brew=1 ;;
  "Linux x86_64") brew=0 ;;
  *) row MISSING "platform" "$os $(uname -m): Bloodshot ships programs for Apple silicon and Linux x86-64 only"; exit 1 ;;
esac
pkg() { if [ "$brew" = 1 ]; then echo "brew install $1"; else echo "install $1 from your distribution"; fi; }

if have python3; then row OK "python3" "$(python3 -V 2>&1 | awk '{print $2}')"; else need "python3" "builds the film; standard library only" "$(pkg python3)"; fi
if have ffmpeg && have ffprobe; then row OK "ffmpeg and ffprobe" "$(ffmpeg -version | awk 'NR==1{print $3}')"
else need "ffmpeg and ffprobe" "encode and check the movie" "$(pkg ffmpeg)"; fi

install="curl -fsSL https://anoma.ly/release/bloodshot/cli/stable/install"
if ! have bloodshot; then
  need "bloodshot" "one signed file, about 8 MB, in ~/.local/bin; also needs curl and jq" "$install | BLOODSHOT_INSTALL_CHANNEL=dev sh"
else
  version="$(bloodshot --version 2>/dev/null)"
  tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
  printf '%s' '{"version":1,"rate":"60","size":[320,180],"media":{"a":{"type":"solid","color":"#FF2A1E"}},"clips":[{"id":"c","src":"a","track":0,"at":0,"in":0,"duration":2}]}' > "$tmp/p.json"
  reply="$(cd "$tmp" && bloodshot project still p.json --at f0 -o p.png 2>&1)"
  if [ -s "$tmp/p.png" ]; then
    row OK "bloodshot" "$version, rendered a test frame"
    for font in Didot-Bold Impact Menlo-Regular; do
      bloodshot project fonts --search "$font" --limit 50 2>/dev/null | grep -q "\"postscript\":\"$font\"" \
        || row NOTE "font $font" "not installed; pass another one to Look() (bloodshot project fonts --search NAME)"
    done
  elif printf '%s' "$reply" | grep -q 'scripts/bloodshot'; then
    # Releases up to 0.1.1 render only inside their own source tree (anomalyco/bloodshot issue 76).
    need "newer bloodshot" "$version cannot render by itself; the dev channel can (about 8 MB, replaces it)" "$install | BLOODSHOT_INSTALL_CHANNEL=dev sh"
  else
    need "working bloodshot" "$version did not render a test frame: $reply" "bloodshot doctor"
  fi
fi

blender="$(command -v blender || ls -d /Applications/Blender.app/Contents/MacOS/Blender "$HOME/Applications/Blender.app/Contents/MacOS/Blender" 2>/dev/null | head -1)"
if [ -n "$blender" ]; then row OK "blender" "$("$blender" --version 2>/dev/null | awk 'NR==1{print $2}'), for the spoor mascot; 4.2 or newer"
elif python3 -c 'import bpy' 2>/dev/null; then row OK "blender" "the bpy package, for the spoor mascot"
else row NOTE "blender" "only needed for the spoor mascot in 3D: $(if [ "$brew" = 1 ]; then echo "brew install --cask blender"; else echo "https://www.blender.org/download/"; fi)"; fi

echo
if [ "$missing" -eq 0 ]; then echo "READY"; exit 0; fi
echo "NOT READY: $missing item(s) missing. Nothing was installed."
exit 1
