#!/bin/bash
# Сборка двух программ NetPulse для macOS: окна (Window.swift) и датчиков (sensors/).
#   compile.sh <папка с исходниками> <куда положить> <arm64|x86_64>
# Её вызывают build.sh (для обоих видов процессоров) и лаунчер при первом запуске, если готовых программ нет.
set -u
SRC="$1"; OUT="$2"; ARCH="$3"
TARGET="$ARCH-apple-macos11.0"
TMP="$(mktemp -d)" || exit 1
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$OUT" || exit 1
# Библиотеки совместимости Swift в новых инструментах Apple собраны не для всех процессоров: для Intel обходимся без них.
OLD=""
if [ "$ARCH" = "x86_64" ]; then OLD="-runtime-compatibility-version none -Xfrontend -disable-autolinking-runtime-compatibility-concurrency"; fi
code=0

if /usr/bin/xcrun swiftc -O -swift-version 5 $OLD -target "$TARGET" -o "$TMP/NetPulseWindow" "$SRC/Window.swift" -framework Cocoa -framework WebKit; then
  mv -f "$TMP/NetPulseWindow" "$OUT/NetPulseWindow"
else
  echo "окно не собралось ($ARCH)"; code=1
fi

if /usr/bin/xcrun clang -O2 -Wall -Wextra -target "$TARGET" -c "$SRC/sensors/Native.c" -o "$TMP/native.o" &&
   /usr/bin/xcrun swiftc -O -wmo -swift-version 5 $OLD -import-objc-header "$SRC/sensors/Native.h" -target "$TARGET" \
     "$SRC/sensors/main.swift" "$TMP/native.o" -framework IOKit -framework CoreWLAN -framework SystemConfiguration -framework AppKit -o "$TMP/NetPulseSensors"; then
  /usr/bin/strip -x "$TMP/NetPulseSensors" 2>/dev/null
  /usr/bin/codesign -s - -f "$TMP/NetPulseSensors" 2>/dev/null
  mv -f "$TMP/NetPulseSensors" "$OUT/NetPulseSensors"
else
  echo "датчики не собрались ($ARCH)"; code=1
fi
exit $code
