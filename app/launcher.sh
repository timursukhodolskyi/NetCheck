#!/bin/bash
# NetCheck — лаунчер (Contents/MacOS/NetCheck). Совместим с bash 3.2 из macOS.
#
# 1. Находит Python 3 (системный /usr/bin/python3 из Command Line Tools или Homebrew).
# 2. Запускает локальный сервер (Resources/run.py) на 127.0.0.1 со случайным портом и токеном.
# 3. Берёт готовое окно (Contents/MacOS/NetCheckWindow, если build.sh собрал его на Mac)
#    или при первом запуске собирает Resources/Window.swift через swiftc в кеш
#    ~/Library/Application Support/NetCheck/bin/ и заменяет этот процесс окном (exec):
#    сервер следит за PID окна и завершается вместе с ним.
# 4. Нет swiftc → интерфейс открывается в браузере, сервер сам выйдет, когда вкладку закроют.
# При любой ошибке — отчёт на Рабочий стол и понятный диалог.

APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
RES="$APP_DIR/Contents/Resources"
SUPPORT="$HOME/Library/Application Support/NetCheck"
LOGDIR="$HOME/Library/Logs/NetCheck"
mkdir -p "$SUPPORT" "$LOGDIR" 2>/dev/null
LOG="$LOGDIR/launcher.log"
SERVER_LOG="$LOGDIR/server-console.log"

# ротация простых журналов
for f in "$LOG" "$SERVER_LOG"; do
  if [ -f "$f" ] && [ "$(wc -c < "$f" 2>/dev/null || echo 0)" -gt 1000000 ]; then mv -f "$f" "$f.1"; fi
done
exec >>"$LOG" 2>&1
echo "=== $(date '+%Y-%m-%d %H:%M:%S') запуск NetCheck из $APP_DIR (macOS $(sw_vers -productVersion 2>/dev/null), $(uname -m))"

SERVER_PID=""
PY=""

dialog() {  # текст, [иконка: stop|caution|note]
  local text="${1//\"/”}"   # прямые кавычки сломали бы строку AppleScript
  /usr/bin/osascript -e "display dialog \"$text\" buttons {\"OK\"} default button 1 with icon ${2:-stop} with title \"NetCheck\"" >/dev/null 2>&1
}

fail() {
  local msg="$1"
  echo "ОШИБКА: $msg"
  if [ -n "$SERVER_PID" ]; then kill "$SERVER_PID" 2>/dev/null; fi
  local stamp; stamp="$(date '+%Y-%m-%d_%H-%M-%S')"
  local report="$HOME/Desktop/NetCheck — ошибка запуска $stamp.txt"
  {
    echo "NetCheck не смог запуститься"
    echo "Время: $(date)"
    echo "Причина: $msg"
    echo
    echo "macOS: $(sw_vers -productVersion 2>/dev/null) ($(sw_vers -buildVersion 2>/dev/null)), $(uname -m)"
    echo "Приложение: $APP_DIR"
    echo "Python: ${PY:-не найден} $( [ -n "$PY" ] && "$PY" -V 2>&1)"
    echo "Command Line Tools: $(/usr/bin/xcode-select -p 2>&1)"
    echo
    echo "--- последние строки журнала запуска ($LOG) ---"
    tail -n 60 "$LOG" 2>/dev/null
    echo
    echo "--- вывод сервера ($SERVER_LOG) ---"
    tail -n 60 "$SERVER_LOG" 2>/dev/null
    echo
    echo "--- журнал сервера ($LOGDIR/netcheck.log) ---"
    tail -n 60 "$LOGDIR/netcheck.log" 2>/dev/null
  } > "$report" 2>&1
  dialog "NetCheck не смог запуститься.\n\n$msg\n\nПодробный отчёт сохранён на Рабочем столе:\n$(basename "$report")"
  exit 1
}

py_ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; }

find_python() {
  # системный python3 — только если стоят Command Line Tools, иначе /usr/bin/python3 покажет окно установки
  if /usr/bin/xcode-select -p >/dev/null 2>&1 && [ -x /usr/bin/python3 ] && py_ok /usr/bin/python3; then
    echo /usr/bin/python3; return 0
  fi
  for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
    if [ -x "$p" ] && py_ok "$p"; then echo "$p"; return 0; fi
  done
  return 1
}

PY="$(find_python)"
if [ -z "$PY" ]; then
  echo "Python 3 не найден"
  answer=$(/usr/bin/osascript -e 'button returned of (display dialog "Для работы NetCheck нужны «Command Line Tools» от Apple (в них есть Python 3 и компилятор окна). Установка бесплатная, занимает несколько минут.\n\nУстановить сейчас? После установки запустите NetCheck ещё раз." buttons {"Отмена", "Установить"} default button 2 with icon caution with title "NetCheck")' 2>/dev/null)
  if [ "$answer" = "Установить" ]; then /usr/bin/xcode-select --install >/dev/null 2>&1; fi
  exit 0
fi
echo "Python: $PY ($("$PY" -V 2>&1))"

# --- сервер
RUNDIR="${TMPDIR:-/tmp}"
PORTFILE="$(mktemp "$RUNDIR/netcheck-port.XXXXXX")" || fail "не удалось создать временный файл"
rm -f "$PORTFILE"
"$PY" -B -E -s "$RES/run.py" --port 0 --port-file "$PORTFILE" --parent-pid $$ --window >>"$SERVER_LOG" 2>&1 &
SERVER_PID=$!
echo "сервер pid $SERVER_PID"
i=0
while [ ! -s "$PORTFILE" ]; do
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    SERVER_PID=""
    fail "локальный сервер завершился сразу после запуска (подробности — в отчёте)"
  fi
  i=$((i + 1))
  if [ "$i" -gt 200 ]; then fail "локальный сервер не ответил за 20 секунд"; fi
  sleep 0.1
done
read -r PORT TOKEN < "$PORTFILE"
rm -f "$PORTFILE"
case "$PORT" in ''|*[!0-9]*) fail "сервер сообщил неверный порт: $PORT";; esac
URL="http://127.0.0.1:$PORT/?t=$TOKEN"
echo "сервер слушает 127.0.0.1:$PORT"

# --- окно
WIN=""
if [ -x "$APP_DIR/Contents/MacOS/NetCheckWindow" ]; then
  WIN="$APP_DIR/Contents/MacOS/NetCheckWindow"
else
  SRC="$RES/Window.swift"
  HASH="$(shasum -a 256 "$SRC" 2>/dev/null | cut -c1-16)"
  OSMAJOR="$(sw_vers -productVersion 2>/dev/null | cut -d. -f1)"
  WIN_DIR="$SUPPORT/bin/$HASH-$(uname -m)-macos$OSMAJOR"
  if [ -x "$WIN_DIR/NetCheck" ]; then
    WIN="$WIN_DIR/NetCheck"
  elif /usr/bin/xcode-select -p >/dev/null 2>&1 && /usr/bin/xcrun --find swiftc >/dev/null 2>&1; then
    echo "собираю окно: $SRC → $WIN_DIR"
    /usr/bin/osascript -e 'display notification "Первый запуск: собираю окно приложения (до минуты)…" with title "NetCheck"' >/dev/null 2>&1
    mkdir -p "$WIN_DIR"
    if /usr/bin/xcrun swiftc -O -o "$WIN_DIR/NetCheck.tmp" "$SRC" -framework Cocoa -framework WebKit; then
      mv -f "$WIN_DIR/NetCheck.tmp" "$WIN_DIR/NetCheck"
      WIN="$WIN_DIR/NetCheck"
      # старые сборки окна больше не нужны
      for d in "$SUPPORT"/bin/*; do [ "$d" != "$WIN_DIR" ] && rm -rf "$d"; done
    else
      echo "сборка окна не удалась — открываю в браузере"
      dialog "Не удалось собрать окно NetCheck (подробности — в ~/Library/Logs/NetCheck/launcher.log).\n\nИнтерфейс откроется в браузере — всё будет работать так же." caution
    fi
  else
    echo "swiftc недоступен — открываю в браузере"
    dialog "Для отдельного окна нужны «Command Line Tools» (команда xcode-select --install).\n\nСейчас интерфейс откроется в браузере — всё будет работать так же." note
  fi
fi

if [ -n "$WIN" ]; then
  echo "окно: $WIN"
  # exec: этот процесс становится окном — PID остаётся тем же, сервер следит за ним (--parent-pid)
  exec "$WIN" --url "$URL" --server-pid "$SERVER_PID" --icon "$RES/AppIcon.icns" --log-dir "$LOGDIR"
fi

# --- запасной вариант: браузер
/usr/bin/open "$URL" || fail "не удалось открыть браузер"
wait "$SERVER_PID"
echo "сервер завершился (код $?)"
exit 0
