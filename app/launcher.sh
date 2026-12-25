#!/bin/bash
# NetPulse — помощник запуска (Contents/Resources/launcher.sh). Совместим с bash 3.2 из macOS.
#
# Главный файл приложения — само окно (Contents/MacOS/NetPulse): macOS 27 не показывает значок в строке меню
# у программы, которую подменил скрипт. Окно вызывает этот файл:
#   --serve ФАЙЛ       найти Python 3 и датчики и стать локальным сервером (exec: окно видит его код завершения).
#                      Сервер запишет в ФАЙЛ «порт ключ». Код 10 — человеку уже всё объяснили, окну говорить нечего.
#   --failed ПРИЧИНА   отчёт на Рабочий стол и понятный диалог.
#
# Если build.sh не смог собрать окно (нет swiftc), главный файл — маленький скрипт, который зовёт этот без --serve:
# при первом запуске окно и датчики собираются в ~/Library/Application Support/NetPulse/bin/ и открываются
# отдельной маленькой программой. Нет swiftc и здесь — интерфейс открывается в браузере.
# --background (автозапуск): без окна, только значок в строке меню. --again: открыть вместо закрывающейся копии.

MODE="first"; ARG=""; BACKGROUND=""; AGAIN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --serve|--failed) MODE="${1#--}"; ARG="${2:-}"; [ $# -gt 1 ] && shift ;;
    --background) BACKGROUND="--background" ;;
    --again) AGAIN="-n" ;;
  esac
  shift
done
APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
RES="$APP_DIR/Contents/Resources"
SUPPORT="$HOME/Library/Application Support/NetPulse"
LOGDIR="$HOME/Library/Logs/NetPulse"
mkdir -p "$SUPPORT" "$LOGDIR" 2>/dev/null
LOG="$LOGDIR/launcher.log"
SERVER_LOG="$LOGDIR/server-console.log"

# ротация простых журналов
for f in "$LOG" "$SERVER_LOG"; do
  if [ -f "$f" ] && [ "$(wc -c < "$f" 2>/dev/null || echo 0)" -gt 1000000 ]; then mv -f "$f" "$f.1"; fi
done
exec >>"$LOG" 2>&1
OSVER="$(sw_vers -productVersion 2>/dev/null)"
ARCH="$(uname -m)"
echo "=== $(date '+%Y-%m-%d %H:%M:%S') $MODE: $APP_DIR (macOS $OSVER, $ARCH) $BACKGROUND"

SERVER_PID=""
PY=""
SENSORS=""

dialog() {  # текст, [иконка: stop|caution|note]
  local text="${1//\"/”}"   # прямые кавычки сломали бы строку AppleScript
  /usr/bin/osascript -e "display dialog \"$text\" buttons {\"OK\"} default button 1 with icon ${2:-stop} with title \"NetPulse\"" >/dev/null 2>&1
}

fail() {
  local msg="$1"
  echo "ОШИБКА: $msg"
  if [ -n "$SERVER_PID" ]; then kill "$SERVER_PID" 2>/dev/null; fi
  local stamp; stamp="$(date '+%Y-%m-%d_%H-%M-%S')"
  local report="$HOME/Desktop/NetPulse — ошибка запуска $stamp.txt"
  {
    echo "NetPulse не смог запуститься"
    echo "Время: $(date)"
    echo "Причина: $msg"
    echo
    echo "macOS: $OSVER ($(sw_vers -buildVersion 2>/dev/null)), $ARCH"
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
    echo "--- журнал сервера ($LOGDIR/netpulse.log) ---"
    tail -n 60 "$LOGDIR/netpulse.log" 2>/dev/null
  } > "$report" 2>&1
  dialog "NetPulse не смог запуститься.\n\n$msg\n\nПодробный отчёт сохранён на Рабочем столе:\n$(basename "$report")"
  exit 1
}

py_ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; }

has_tools() { /usr/bin/xcode-select -p >/dev/null 2>&1; }

find_python() {
  # системный python3 — только если стоят Command Line Tools, иначе /usr/bin/python3 покажет окно установки
  if has_tools && [ -x /usr/bin/python3 ] && py_ok /usr/bin/python3; then
    echo /usr/bin/python3; return 0
  fi
  for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
    if [ -x "$p" ] && py_ok "$p"; then echo "$p"; return 0; fi
  done
  return 1
}

PY="$(find_python)"
if [ "$MODE" = "failed" ]; then fail "$ARG"; fi
if [ -z "$PY" ]; then
  echo "Python 3 не найден"
  answer=$(/usr/bin/osascript -e 'button returned of (display dialog "Для работы NetPulse нужны «Command Line Tools» от Apple (в них есть Python 3 и компилятор окна). Установка бесплатная, занимает несколько минут.\n\nУстановить сейчас? После установки запустите NetPulse ещё раз." buttons {"Отмена", "Установить"} default button 2 with icon caution with title "NetPulse")' 2>/dev/null)
  if [ "$answer" = "Установить" ]; then /usr/bin/xcode-select --install >/dev/null 2>&1; fi
  exit 10
fi
echo "Python: $PY ($("$PY" -V 2>&1))"

serve() {  # программа датчиков, остальное — параметры run.py. Этот процесс становится сервером
  export NETCHECK_APP_PATH="$APP_DIR"
  export NETCHECK_SENSORS="$1"
  shift
  echo "датчики: ${NETCHECK_SENSORS:-нет}"
  exec "$PY" -B -E -s "$RES/run.py" --port 0 "$@" >>"$SERVER_LOG" 2>&1
}

# --- готовые программы: из приложения или собранные при первом запуске
HASH="$(cat "$RES/Window.swift" "$RES/compile.sh" "$RES"/sensors/* 2>/dev/null | shasum -a 256 | cut -c1-16)"
BIN="$SUPPORT/bin/$HASH-$ARCH-macos${OSVER%%.*}"
for f in "$APP_DIR/Contents/MacOS/NetPulseSensors" "$BIN/NetPulseSensors"; do
  if [ -x "$f" ]; then SENSORS="$f"; break; fi
done

if [ "$MODE" = "serve" ]; then
  [ -n "$ARG" ] || fail "окно не сказало, куда записать адрес сервера"
  : > "$ARG"      # всё нужное нашлось: с этой минуты окно ждёт ответа сервера
  serve "$SENSORS" --port-file "$ARG" --parent-pid "$PPID" --window
fi

# --- первый запуск приложения без готового окна
WINDOW_PROBLEM=""
MINI="$BIN/NetPulse.app"
if [ ! -x "$MINI/Contents/MacOS/NetPulse" ] || [ -z "$SENSORS" ]; then
  if has_tools && /usr/bin/xcrun --find swiftc >/dev/null 2>&1; then
    echo "первый запуск: собираю окно и программу датчиков → $BIN"
    /usr/bin/osascript -e 'display notification "Первый запуск: собираю окно и датчики. Это займёт до минуты." with title "NetPulse"' >/dev/null 2>&1
    /bin/bash "$RES/compile.sh" "$RES" "$BIN" "$ARCH" || echo "собралось не всё"
    if [ -x "$BIN/NetPulseWindow" ]; then
      rm -rf "$MINI"
      mkdir -p "$MINI/Contents/MacOS" "$MINI/Contents/Resources" &&
        cp "$APP_DIR/Contents/Info.plist" "$MINI/Contents/" && cp "$RES/AppIcon.icns" "$MINI/Contents/Resources/" &&
        mv "$BIN/NetPulseWindow" "$MINI/Contents/MacOS/NetPulse" && /usr/bin/codesign --force --sign - "$MINI"
    fi
    # сборки прошлых версий больше не нужны
    for d in "$SUPPORT"/bin/*; do [ "$d" != "$BIN" ] && rm -rf "$d"; done
    [ -x "$BIN/NetPulseSensors" ] && SENSORS="$BIN/NetPulseSensors"
    [ -x "$MINI/Contents/MacOS/NetPulse" ] || WINDOW_PROBLEM="build"
  elif [ ! -x "$MINI/Contents/MacOS/NetPulse" ]; then
    WINDOW_PROBLEM="tools"
  fi
fi
if [ -z "$WINDOW_PROBLEM" ]; then
  # Программа из bin одна и та же: повторный запуск покажет уже открытое окно.
  if /usr/bin/open $AGAIN "$MINI" --args --app "$APP_DIR" $BACKGROUND; then exit 0; fi
  WINDOW_PROBLEM="build"
fi

# --- запасной вариант: браузер
PORTFILE="$(mktemp "${TMPDIR:-/tmp}/netpulse-port.XXXXXX")" || fail "не удалось создать временный файл"
rm -f "$PORTFILE"
serve "$SENSORS" --port-file "$PORTFILE" --parent-pid $$ &
SERVER_PID=$!
echo "сервер pid $SERVER_PID"
i=0
while [ ! -s "$PORTFILE" ]; do
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    SERVER_PID=""
    fail "локальный сервер завершился сразу после запуска (подробности — в отчёте)"
  fi
  i=$((i + 1))
  if [ "$i" -gt 400 ]; then fail "локальный сервер не ответил за 20 секунд"; fi
  sleep 0.05
done
read -r PORT TOKEN < "$PORTFILE"
rm -f "$PORTFILE"
case "$PORT" in ''|*[!0-9]*) fail "сервер сообщил неверный порт: $PORT";; esac
URL="http://127.0.0.1:$PORT/?t=$TOKEN"
echo "сервер слушает 127.0.0.1:$PORT"

if [ "$WINDOW_PROBLEM" = "tools" ]; then
  dialog "Для отдельного окна и показателей Mac нужны «Command Line Tools» (команда xcode-select --install).\n\nСейчас интерфейс откроется в браузере: проверки сети работают так же." note
else
  dialog "Не удалось собрать окно NetPulse (подробности — в ~/Library/Logs/NetPulse/launcher.log).\n\nИнтерфейс откроется в браузере: проверки сети работают так же." caution
fi
/usr/bin/open "$URL" || fail "не удалось открыть браузер"
wait "$SERVER_PID"
echo "сервер завершился (код $?)"
exit 0
