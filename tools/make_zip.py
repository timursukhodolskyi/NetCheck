#!/usr/bin/env python3
"""Упаковать NetCheck.app в zip с сохранением прав (исполняемые файлы остаются исполняемыми).

Используется build.sh там, где нет ditto (Linux). На macOS build.sh вызывает ditto.
    python3 tools/make_zip.py dist/NetCheck.app dist/NetCheck-2.0.0.zip
"""
import os
import stat
import sys
import zipfile


def main(src: str, dst: str) -> int:
    src = os.path.abspath(src)
    base = os.path.dirname(src)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for root, dirs, files in os.walk(src):
            dirs.sort()
            rel_root = os.path.relpath(root, base)
            info = zipfile.ZipInfo(rel_root + "/")
            info.external_attr = (stat.S_IFDIR | 0o755) << 16
            info.create_system = 3  # Unix: права сохраняются при распаковке в Finder/Archive Utility
            z.writestr(info, b"")
            for name in sorted(files):
                if name in (".DS_Store",) or name.endswith(".pyc"):
                    continue
                full = os.path.join(root, name)
                st = os.stat(full)
                zi = zipfile.ZipInfo.from_file(full, os.path.relpath(full, base))
                zi.create_system = 3
                zi.external_attr = (stat.S_IFREG | (st.st_mode & 0o777)) << 16
                zi.compress_type = zipfile.ZIP_DEFLATED
                with open(full, "rb") as f:
                    z.writestr(zi, f.read())
    print("zip:", dst)
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
