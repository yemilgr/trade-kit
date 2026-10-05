#!/usr/bin/env bash
# Build trade-kit as a standalone binary and install it into a folder on PATH.
#
# Usage:
#   ./installer.sh                         # installs to ~/.local/bin
#   INSTALL_DIR=/usr/local/bin ./installer.sh
set -euo pipefail

APP_NAME="trade-kit"
INSTALL_DIR="${INSTALL_DIR:-$HOME/.local/bin}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cd "$ROOT"

if ! command -v uv >/dev/null 2>&1; then
  echo "error: uv is not installed (https://docs.astral.sh/uv/)" >&2
  exit 1
fi

echo "==> Syncing dependencies"
uv sync

echo "==> Building $APP_NAME binary"
uv run --with pyinstaller pyinstaller \
  --onefile \
  --noconfirm \
  --clean \
  --log-level WARN \
  --name "$APP_NAME" \
  --add-data "$ROOT/app.tcss:." \
  --collect-data textual \
  --specpath build \
  app.py

echo "==> Installing to $INSTALL_DIR"
mkdir -p "$INSTALL_DIR"
mv -f "dist/$APP_NAME" "$INSTALL_DIR/$APP_NAME"

echo "==> Installed $INSTALL_DIR/$APP_NAME"

# The binary reads its settings from ~/.config/trade-kit/.env; link it to the
# project's .env so there is a single file to edit.
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/trade-kit"
mkdir -p "$CONFIG_DIR"
if [ ! -f "$ROOT/.env" ]; then
  echo "warning: $ROOT/.env not found; copy .env.example to .env and re-run" >&2
elif [ -e "$CONFIG_DIR/.env" ] && [ ! -L "$CONFIG_DIR/.env" ]; then
  echo "warning: $CONFIG_DIR/.env is a regular file; leaving it untouched" >&2
else
  ln -sfn "$ROOT/.env" "$CONFIG_DIR/.env"
  echo "==> Linked $CONFIG_DIR/.env -> $ROOT/.env"
fi

case ":$PATH:" in
  *":$INSTALL_DIR:"*) ;;
  *) echo "warning: $INSTALL_DIR is not on your PATH; add it to your shell profile" >&2 ;;
esac
