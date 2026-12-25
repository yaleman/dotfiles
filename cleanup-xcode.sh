#!/bin/bash

TARGET_PATH="${1:-$HOME/Projects}"

# swift package clean requires Package.swift; the presence of an Xcode
# project alone does not establish a Swift package.
if command -v swift >/dev/null && command -v fd >/dev/null; then
  fd '^Package\.swift$' --no-ignore --type f "$TARGET_PATH" --exclude .build --exclude .git --exclude .venv --exclude node_modules --exec bash -c 'cd "$(dirname "$1")" && swift package clean' _ {}
fi

if [ -d "$HOME/Library/Developer/Xcode/DerivedData" ]; then
  echo "Cleaning DerivedData..."
  find "$HOME/Library/Developer/Xcode/DerivedData" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
fi

# TODO: clean up old versions of Device Support
# $HOME/Library/Developer/Xcode/iOS\ DeviceSupport
# drwxr-xr-x   8 yaleman  staff  256 Aug  5 10:04 iPad16,1 26.5 (23F77)
# drwxr-xr-x   8 yaleman  staff  256 Jul 29 23:07 iPhone17,1 26.5.2 (23F84)
# drwxr-xr-x   8 yaleman  staff  256 Aug 18 16:03 iPhone17,1 26.6 (23G71)
# drwxr-xr-x   8 yaleman  staff  256 Aug 19 14:59 iPhone17,1 26.6.1 (23G83)

