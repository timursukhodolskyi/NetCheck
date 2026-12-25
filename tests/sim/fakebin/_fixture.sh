# общий помощник: путь к fixtures и состояние связи («», offline или nowifi — см. model.py)
FIX="$(cd "$(dirname "$0")/../../fixtures" && pwd)"
NET="$(cat "$NETCHECK_SIM_NET" 2>/dev/null)"
