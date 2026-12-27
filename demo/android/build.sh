#!/bin/bash
set -euo pipefail

# 작업 경로와 SDK/JDK를 선택한다.
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SDK="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home}"
export PATH="$JAVA_HOME/bin:$PATH"
BT="$SDK/build-tools/$(ls "$SDK/build-tools" | sort -V | tail -1)"
PL="$SDK/platforms/$(ls "$SDK/platforms" | sort -V | tail -1)/android.jar"
OUT="$ROOT/demo/build"

# 빌드 출력 디렉터리를 준비한다.
mkdir -p "$OUT/android/classes" "$OUT/android/dex"

# 리소스를 컴파일한다.
"$BT/aapt2" compile --dir "$ROOT/demo/android/res" -o "$OUT/android/resources.zip"

# 리소스를 링크하고 R.java를 생성한다.
"$BT/aapt2" link -o "$OUT/android/base.apk" -I "$PL" --manifest "$ROOT/demo/android/AndroidManifest.xml" --java "$OUT/android" "$OUT/android/resources.zip"

# Java 소스를 컴파일한다.
javac --release 11 -encoding UTF-8 -classpath "$PL" -d "$OUT/android/classes" "$OUT/android/dev/simap/pad/R.java" "$ROOT/demo/android/src/dev/simap/pad/PadActivity.java"

# 클래스 목록을 만들고 DEX로 변환한다.
find "$OUT/android/classes" -name '*.class' > "$OUT/android/classes.txt"
"$BT/d8" --lib "$PL" --min-api 26 --output "$OUT/android/dex" @"$OUT/android/classes.txt"

# APK에 classes.dex를 추가한다.
cp "$OUT/android/base.apk" "$OUT/android/unsigned.apk"
(cd "$OUT/android/dex" && zip -q -j "$OUT/android/unsigned.apk" classes.dex)

# APK 내부 정렬을 맞춘다.
"$BT/zipalign" -f 4 "$OUT/android/unsigned.apk" "$OUT/SimapPad.apk"

# 없으면 디버그 키스토어를 생성한다.
if [ ! -f "$OUT/debug.keystore" ]; then
 keytool -genkeypair -keystore "$OUT/debug.keystore" -storepass android -keypass android -alias androiddebugkey -dname 'CN=Android Debug,O=Android,C=US' -keyalg RSA -validity 10000
fi

# 디버그 키로 서명한다.
"$BT/apksigner" sign --ks "$OUT/debug.keystore" --ks-pass pass:android "$OUT/SimapPad.apk"

# 서명과 패키지 정보를 확인한다.
"$BT/apksigner" verify "$OUT/SimapPad.apk"
"$BT/aapt2" dump badging "$OUT/SimapPad.apk"
