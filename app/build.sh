#!/bin/bash
# Builds "UI Automate.app" into app/build/. Run from anywhere: app/build.sh
set -euo pipefail
cd "$(dirname "$0")"
root="$(cd .. && pwd)"
app="build/UI Automate.app"

swift build -c release
rm -rf "$app"
mkdir -p "$app/Contents/MacOS"
cp .build/release/UIAutomate "$app/Contents/MacOS/UIAutomate"
sed "s#__ENGINE_ROOT__#$root#" Info.plist > "$app/Contents/Info.plist"

# Ad-hoc signature: enough to run locally. macOS ties permissions to it, so a rebuild drops
# UI Automate from Privacy & Security → Accessibility; add it back with + and reopen the app.
codesign --force --sign - --identifier local.uiautomate.assistant "$app"
echo "Built $root/app/$app"
