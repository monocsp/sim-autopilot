#!/bin/bash
# 데모 앱을 시뮬레이터용 .app 번들로 빌드한다. Xcode 프로젝트 없이 swiftc만 쓴다.
set -euo pipefail
cd "$(dirname "$0")"

APP=build/SimapDemo.app
ARCH=$(uname -m)
rm -rf build && mkdir -p "$APP"

xcrun -sdk iphonesimulator swiftc \
  -target "${ARCH}-apple-ios17.0-simulator" \
  -parse-as-library -O \
  DemoApp.swift -o "$APP/SimapDemo"

cat > "$APP/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>SimapDemo</string>
  <key>CFBundleIdentifier</key><string>dev.simap.demo</string>
  <key>CFBundleName</key><string>SimapDemo</string>
  <key>CFBundleDisplayName</key><string>Simap 데모</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>MinimumOSVersion</key><string>17.0</string>
  <key>UILaunchScreen</key><dict/>
  <key>UIDeviceFamily</key><array><integer>1</integer></array>
  <key>CFBundleSupportedPlatforms</key><array><string>iPhoneSimulator</string></array>
</dict>
</plist>
PLIST

codesign --force --sign - "$APP" >/dev/null 2>&1 || true
echo "$PWD/$APP"
