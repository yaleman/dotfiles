#!/bin/bash
set -eu
cache="${SCCACHE_DIR:-$HOME/Library/Caches/Mozilla.sccache}"
if [ ! -d "$cache" ]; then
  echo "sccache cache not present"
  exit 0
fi
# Never follow a symlink, or delete an arbitrary environment-provided root.
if [ "$cache" != "$HOME/Library/Caches/Mozilla.sccache" ] || [ -L "$cache" ]; then
  echo "Custom/symlinked sccache location; clean manually: $cache" >&2
  exit 1
fi
find "$cache" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
