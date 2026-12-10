"""Запуск сервера NetCheck из Contents/Resources (лаунчер: python3 -E -s run.py ...)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

if sys.version_info < (3, 8):
    sys.stderr.write("NetCheck требует Python 3.8 или новее (сейчас %s)\n" % sys.version.split()[0])
    sys.exit(4)



def _use_update() -> None:
    """Подключить установленное обновление (Application Support/NetCheck/app/<версия>), если оно новее
    и его подпись и файлы проверены КОДОМ ЭТОГО ПРИЛОЖЕНИЯ. Иначе работаем на встроенной версии."""
    if os.environ.get("NETCHECK_NO_UPDATES"):
        return
    try:
        from netcheck import __version__ as bundled, paths, update
        sel = update.select(paths.data_dir(), bundled)
    except Exception as e:  # обновление никогда не должно мешать запуску
        sys.stderr.write("NetCheck: проверка обновления: %s\n" % e)
        return
    for name in [m for m in sys.modules if m == "netcheck" or m.startswith("netcheck.")]:
        del sys.modules[name]
    if sel:
        path, ver = sel
        sys.path.insert(0, path)
        os.environ["NETCHECK_WEB_DIR"] = os.path.join(path, "web")
        os.environ["NETCHECK_BASE_VERSION"] = bundled
        sys.stderr.write("NetCheck: работаю на обновлении %s (встроенная версия %s)\n" % (ver, bundled))


_use_update()
from netcheck.main import main  # noqa: E402

sys.exit(main())
