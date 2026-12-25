#!/usr/bin/env bash
# Setup for Splat Local on Apple Silicon macOS.
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
need() { command -v "$1" >/dev/null 2>&1; }

need brew || { echo "Homebrew required: https://brew.sh"; exit 1; }
if ! need ffmpeg; then
  say "Installing ffmpeg"
  brew install ffmpeg
elif ! ffmpeg -version >/dev/null 2>&1; then
  # On PATH but dead: a codec library it links to was upgraded underneath it.
  say "ffmpeg is installed but does not start. Repairing it"
  # Judged by whether ffmpeg starts: brew also exits non-zero when some unrelated package that
  # shares a library could not be upgraded.
  brew upgrade ffmpeg || true
  ffmpeg -version >/dev/null 2>&1 || brew reinstall ffmpeg
fi
need uv || { say "Installing uv"; brew install uv; }

say "Syncing Python environment (fastapi, pycolmap, sharp-frames...)"
uv sync

# The revision the presets were measured on, and the one the browser creator pins.
BRUSH_REV=3b80985709e2ec04fd6c8622a40e36473647a8e0

# Brush splat trainer: prefer a from-source build (newer quality flags), else prebuilt release.
if [[ ! -x vendor/brush_src/target/release/brush && ! -x vendor/brush ]]; then
  if need cargo; then
    say "Building Brush from source (one-time, ~5-10 min)"
    if [[ ! -d vendor/brush_src ]]; then
      git clone --filter=blob:none --no-checkout https://github.com/ArthurBrussee/brush vendor/brush_src
      git -C vendor/brush_src checkout --detach "$BRUSH_REV"
    fi
    (cd vendor/brush_src && cargo build --release --locked -p brush-app) ||
      say "Brush did not build from source, using the prebuilt release instead"
  fi
  if [[ ! -x vendor/brush_src/target/release/brush ]]; then
    say "Downloading Brush v0.3.0 prebuilt binary"
    curl -fsSL https://github.com/ArthurBrussee/brush/releases/download/v0.3.0/brush-app-aarch64-apple-darwin.tar.xz |
      tar xJ -C vendor
    mv vendor/brush-app-aarch64-apple-darwin/brush_app vendor/brush
    rm -rf vendor/brush-app-aarch64-apple-darwin
    chmod +x vendor/brush
  fi
fi

# Optional: splat cleanup/compression (.spz/.sog exports)
if need npm; then
  say "Priming splat-transform (optional, for cleanup + .spz/.sog export)"
  npx --yes "$(.venv/bin/python -c 'from server.stages.export import SPLAT_TRANSFORM as s; print(s)')" \
    --version >/dev/null 2>&1 || true
fi

say "Checking that everything runs"
.venv/bin/python -m server.doctor

say "Done. Start the app with:  ./run.sh   (then open http://127.0.0.1:8000)"
