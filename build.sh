#!/bin/bash
# Сборка NetPulse.app и архива для передачи.
#
#   ./build.sh            — проверки + тесты + dist/NetPulse.app + dist/NetPulse-<версия>.zip
#   ./build.sh --no-tests — без тестов
#
# На Mac с Command Line Tools дополнительно:
#   * окно и программа датчиков собираются заранее для обоих видов процессоров (arm64 + x86_64)
#     и кладутся в Contents/MacOS — тогда на другом Mac swiftc не нужен;
#   * приложение подписывается ad-hoc (codesign -s -), архив делается через ditto.
# Без них приложение соберёт окно и датчики само при первом запуске.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
RUN_TESTS=1
for a in "$@"; do
  case "$a" in
    --no-tests) RUN_TESTS=0 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "неизвестный параметр: $a"; exit 2 ;;
  esac
done

PY="${PYTHON:-python3}"
VERSION="$("$PY" -c "import re; print(re.search(r'__version__ = \"(.+)\"', open('app/netcheck/__init__.py', encoding='utf-8').read()).group(1))")"
BUILD_NUM="$(date +%Y%m%d%H%M)"
DIST="$ROOT/dist"
APP="$DIST/NetPulse.app"
echo "== NetPulse $VERSION (сборка $BUILD_NUM)"

echo "== проверка синтаксиса"
"$PY" - <<'PYEOF'
import json, pathlib, plistlib, sys
bad = 0
for p in sorted(pathlib.Path("app").rglob("*.py")):
    try:
        compile(p.read_text(encoding="utf-8"), str(p), "exec")
    except SyntaxError as e:
        print("ОШИБКА:", e); bad += 1
json.load(open("app/netcheck/servers.json", encoding="utf-8"))
json.load(open("app/netcheck/steam_sdr_snapshot.json", encoding="utf-8"))
plistlib.load(open("app/Info.plist", "rb"))
sys.exit(1 if bad else 0)
PYEOF
bash -n app/launcher.sh
bash -n app/compile.sh

if [ "$RUN_TESTS" = 1 ]; then
  echo "== тесты"
  PYTHONDONTWRITEBYTECODE=1 "$PY" -m unittest discover -s tests -t . -q
fi

echo "== сборка $APP"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
sed -e "s/__VERSION__/$VERSION/" -e "s/__BUILD__/$BUILD_NUM/" app/Info.plist > "$APP/Contents/Info.plist"
# Запасной главный файл: соберёт окно при первом запуске. Если окно собирается здесь, оно встанет на это место.
printf '#!/bin/bash\nexec /bin/bash "$(cd "$(dirname "$0")/../Resources" && pwd)/launcher.sh" "$@"\n' > "$APP/Contents/MacOS/NetPulse"
chmod 755 "$APP/Contents/MacOS/NetPulse"
cp app/run.py app/launcher.sh app/Window.swift app/compile.sh app/AppIcon.icns "$APP/Contents/Resources/"
cp -R app/netcheck app/web app/sensors "$APP/Contents/Resources/"
find "$APP" -name "__pycache__" -type d -prune -exec rm -rf {} +
find "$APP" -name ".DS_Store" -delete

if [ "$(uname)" = "Darwin" ] && xcode-select -p >/dev/null 2>&1 && xcrun --find swiftc >/dev/null 2>&1; then
  echo "== macOS: собираю окно и датчики (arm64 и x86_64)"
  TMPB="$(mktemp -d)"
  if bash app/compile.sh app "$TMPB/arm64" arm64 && bash app/compile.sh app "$TMPB/x86_64" x86_64; then
    rm -f "$APP/Contents/MacOS/NetPulse"
    lipo -create -output "$APP/Contents/MacOS/NetPulse" "$TMPB/arm64/NetPulseWindow" "$TMPB/x86_64/NetPulseWindow"
    lipo -create -output "$APP/Contents/MacOS/NetPulseSensors" "$TMPB/arm64/NetPulseSensors" "$TMPB/x86_64/NetPulseSensors"
    chmod 755 "$APP/Contents/MacOS/"*
    codesign --force --sign - "$APP/Contents/MacOS/NetPulseSensors"
  else
    echo "   собралось не всё: недостающее соберётся на Mac при первом запуске"
  fi
  rm -rf "$TMPB"
  echo "== ad-hoc подпись"
  codesign --force --sign - "$APP" && codesign --verify --deep "$APP" && echo "   подпись в порядке"
else
  echo "   (не macOS или нет swiftc: окно и датчики соберутся на Mac при первом запуске)"
fi

ZIP="$DIST/NetPulse-$VERSION.zip"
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
echo "Запуск: двойной щелчок по NetPulse.app. Первый раз macOS спросит: Системные настройки → Конфиденциальность и безопасность → «Всё равно открыть»."
