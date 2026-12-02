#!/bin/zsh
set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="Grooved"
APP_BUNDLE="${APP_NAME}.app"
MODULE_CACHE="/tmp/swift-module-cache"

echo "🔨 [1/4] Compiling Apple Silicon Vision engine (engine/swing_vision)..."
swiftc -O -module-cache-path "${MODULE_CACHE}" \
  engine/SwingVisionEngine.swift \
  -o engine/swing_vision

echo "🎨 [2/4] Generating macOS AppIcon.icns & compiling ${APP_BUNDLE}..."
rm -rf "${APP_BUNDLE}"
mkdir -p "${APP_BUNDLE}/Contents/MacOS"
mkdir -p "${APP_BUNDLE}/Contents/Resources/engine"

python3 scripts/generate_icon.py "${APP_BUNDLE}/Contents/Resources/AppIcon.icns"

echo "📦 [3/4] Compiling native macOS ${APP_BUNDLE} binary..."

swiftc -O -module-cache-path "${MODULE_CACHE}" \
  macos/GroovedApp.swift \
  -framework Cocoa \
  -framework WebKit \
  -framework UniformTypeIdentifiers \
  -o "${APP_BUNDLE}/Contents/MacOS/${APP_NAME}"

echo "📂 [4/4] Bundling Studio runtime & Info.plist..."
cp -R backend "${APP_BUNDLE}/Contents/Resources/backend"
rm -rf "${APP_BUNDLE}/Contents/Resources/backend/__pycache__"
cp -R frontend "${APP_BUNDLE}/Contents/Resources/frontend"
cp engine/swing_vision "${APP_BUNDLE}/Contents/Resources/engine/swing_vision"

cat > "${APP_BUNDLE}/Contents/Info.plist" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>Grooved</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>com.thematthewturner.grooved</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Grooved</string>
  <key>CFBundleDisplayName</key>
  <string>Grooved</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>1.1.0</string>
  <key>CFBundleVersion</key>
  <string>110</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key>
    <true/>
  </dict>
</dict>
</plist>
EOF

codesign --force --deep --sign - "${APP_BUNDLE}" 2>/dev/null || true
echo "✅ Built native macOS app: $(pwd)/${APP_BUNDLE}"
