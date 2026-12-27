#!/bin/bash
# 데모 앱 다섯 개를 시뮬레이터용 .app 번들로 빌드한다. Xcode 프로젝트 없이 swiftc만 쓴다.
set -euo pipefail
cd "$(dirname "$0")"

ARCH=$(uname -m)
mkdir -p build && rm -rf build/*.app  # 안드로이드 데모(build/SimapPad.apk)는 남긴다

# build_app 번들이름 소스파일 번들ID 표시이름
build_app() {
  local name=$1 source=$2 bundle=$3 title=$4
  local app="build/$name.app"
  mkdir -p "$app"
  xcrun -sdk iphonesimulator swiftc \
    -target "${ARCH}-apple-ios17.0-simulator" \
    -parse-as-library -O \
    "$source" -o "$app/$name"
  cat > "$app/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>$name</string>
  <key>CFBundleIdentifier</key><string>$bundle</string>
  <key>CFBundleName</key><string>$name</string>
  <key>CFBundleDisplayName</key><string>$title</string>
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
  codesign --force --sign - "$app" >/dev/null 2>&1 || true
  echo "$PWD/$app"
}

build_app SimapDemo DemoApp.swift dev.simap.demo "Simap 데모"      # 카운터·목록·입력 (E2E 시나리오용)
build_app SimapRoutes RouteApp.swift dev.simap.routes "Simap 경로"  # 여러 화면과 함정 (화면 탐색용)
build_app SimapMaze MazeApp.swift dev.simap.maze "Simap 미로"        # 경로가 많은 앱 (화면 26개)
build_app SimapPad PadApp.swift dev.simap.pad "Simap 버튼판"         # 버튼이 많은 앱 (버튼 200개쯤)
build_app SimapShop ShopApp.swift dev.simap.shop "Simap 상점"        # 경로도 버튼도 많은 앱
