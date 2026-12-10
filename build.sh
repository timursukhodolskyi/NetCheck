#!/bin/bash
# Сборка NetCheck.app и архива для передачи.
#
#   ./build.sh            — проверки + тесты + dist/NetCheck.app + dist/NetCheck-<версия>.zip
#   ./build.sh --no-tests — без тестов
#
# На Mac с Command Line Tools дополнительно:
#   * окно (Window.swift) собирается заранее как universal-бинарник (arm64 + x86_64) в
#     Contents/MacOS/NetCheckWindow — тогда на целевом Mac swiftc не нужен;
#   * приложение подписывается ad-hoc (codesign -s -), архив делается через ditto.
# Иконка: берётся исходная из old/NetCheck.app (если папка old/ лежит рядом или уровнем выше),
# иначе — app/AppIcon.icns.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
RUN_TESTS=1
for a in "$@"; do
  case "$a" in
    --no-tests) RUN_TESTS=0 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "неизвестный параметр: $a"; exit 2 ;;
  esac
done

PY="${PYTHON:-python3}"
VERSION="$("$PY" -c "import re; print(re.search(r'__version__ = \"(.+)\"', open('app/netcheck/__init__.py').read()).group(1))")"
BUILD_NUM="$(date +%Y%m%d%H%M)"
DIST="$ROOT/dist"
APP="$DIST/NetCheck.app"
echo "== NetCheck $VERSION (сборка $BUILD_NUM)"

echo "== проверка синтаксиса Python"
"$PY" - <<'EOF'
import pathlib, sys
bad = 0
for p in sorted(pathlib.Path("app").rglob("*.py")):
    try:
        compile(p.read_text(encoding="utf-8"), str(p), "exec")
    except SyntaxError as e:
        print("ОШИБКА:", e); bad += 1
import json
json.load(open("app/netcheck/servers.json", encoding="utf-8"))
json.load(open("app/netcheck/steam_sdr_snapshot.json", encoding="utf-8"))
sys.exit(1 if bad else 0)
EOF
bash -n app/launcher.sh

if [ "$RUN_TESTS" = 1 ]; then
  echo "== тесты"
  PYTHONDONTWRITEBYTECODE=1 "$PY" -m unittest discover -s tests -t . -q
fi

echo "== сборка $APP"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
sed -e "s/__VERSION__/$VERSION/" -e "s/__BUILD__/$BUILD_NUM/" app/Info.plist > "$APP/Contents/Info.plist"
cp app/launcher.sh "$APP/Contents/MacOS/NetCheck"
chmod 755 "$APP/Contents/MacOS/NetCheck"
cp app/run.py app/Window.swift "$APP/Contents/Resources/"
cp -R app/netcheck app/web "$APP/Contents/Resources/"
find "$APP" -name "__pycache__" -type d -prune -exec rm -rf {} +
find "$APP" -name ".DS_Store" -delete

ICON="app/AppIcon.icns"
for cand in "old/NetCheck.app/Contents/Resources/AppIcon.icns" "../old/NetCheck.app/Contents/Resources/AppIcon.icns"; do
  if [ -f "$cand" ]; then ICON="$cand"; echo "   иконка из старой версии: $cand"; break; fi
done
[ "$ICON" = "app/AppIcon.icns" ] && echo "   иконка: app/AppIcon.icns (старая версия не найдена в old/)"
cp "$ICON" "$APP/Contents/Resources/AppIcon.icns"

if [ "$(uname)" = "Darwin" ] && xcode-select -p >/dev/null 2>&1 && xcrun --find swiftc >/dev/null 2>&1; then
  echo "== macOS: собираю окно (universal)"
  TMPB="$(mktemp -d)"
  ok=1
  for arch in arm64 x86_64; do
    if ! xcrun swiftc -O -target "$arch-apple-macos11.0" -o "$TMPB/win-$arch" app/Window.swift -framework Cocoa -framework WebKit; then
      ok=0; echo "   не удалось собрать для $arch — окно соберётся при первом запуске"
    fi
  done
  if [ "$ok" = 1 ]; then
    lipo -create -output "$APP/Contents/MacOS/NetCheckWindow" "$TMPB/win-arm64" "$TMPB/win-x86_64"
    chmod 755 "$APP/Contents/MacOS/NetCheckWindow"
  fi
  rm -rf "$TMPB"
  echo "== ad-hoc подпись"
  codesign --force --deep --sign - "$APP" && codesign --verify --deep "$APP" && echo "   подпись в порядке"
else
  echo "   (не macOS или нет swiftc: окно соберётся на Mac при первом запуске)"
fi

ZIP="$DIST/NetCheck-$VERSION.zip"
rm -f "$ZIP"
echo "== архив $ZIP"
if command -v ditto >/dev/null 2>&1; then
  ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
else
  "$PY" tools/make_zip.py "$APP" "$ZIP"
fi

if [ -f signing/update-key.pem ] && command -v openssl >/dev/null 2>&1; then
  echo "== пакет обновления"
  "$PY" tools/make_update.py || echo "   пакет обновления не собран"
fi

echo
echo "Готово:"
echo "  $APP"
echo "  $ZIP ($(du -h "$ZIP" | cut -f1))"
echo "Запуск: двойной клик по NetCheck.app. Первый раз macOS спросит: Системные настройки → Конфиденциальность и безопасность → «Всё равно открыть»."
