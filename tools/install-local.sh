#!/usr/bin/env bash
# Install Musika for the current user (launcher symlink + desktop entry).
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"

mkdir -p "$BIN_DIR" "$APP_DIR" "${HOME}/.local/share/icons"
ln -sf "$ROOT/musika" "$BIN_DIR/musika"
ln -sf "$ROOT/musika-cli" "$BIN_DIR/musika-cli"
ln -sf "$ROOT/musika-mcp" "$BIN_DIR/musika-mcp"

sed "s|^Exec=musika$|Exec=${BIN_DIR}/musika|" \
    "$ROOT/data/musika.desktop" > "$APP_DIR/musika.desktop"

cp -r "$ROOT/data/icons/hicolor" "${HOME}/.local/share/icons/"
mkdir -p "${HOME}/.local/share/musika"
rm -rf "${HOME}/.local/share/musika/radio"
cp -r "$ROOT/data/radio" "${HOME}/.local/share/musika/"
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f "${HOME}/.local/share/icons/hicolor" || true
fi

echo "Installed:"
echo "  $BIN_DIR/musika"
echo "  $BIN_DIR/musika-cli"
echo "  $BIN_DIR/musika-mcp"
echo "  $APP_DIR/musika.desktop"
echo "  ${HOME}/.local/share/icons/hicolor/ (Musika icon)"
echo
echo "Make sure $BIN_DIR is on your PATH."
