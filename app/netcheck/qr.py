"""QR-код без сторонних библиотек: байтовый режим, уровень коррекции M, версии 1–10 (до 213 байт).

Нужен один раз: показать адрес подключения телефона. → список строк из «0» и «1», без полей.
"""
from __future__ import annotations

from typing import List, Optional

# версия: (байтов коррекции в блоке, [(блоков, байтов данных в блоке), …], центры выравнивающих узоров)
_VERSIONS = {
    1: (10, [(1, 16)], []), 2: (16, [(1, 28)], [6, 18]), 3: (26, [(1, 44)], [6, 22]), 4: (18, [(2, 32)], [6, 26]),
    5: (24, [(2, 43)], [6, 30]), 6: (16, [(4, 27)], [6, 34]), 7: (18, [(4, 31)], [6, 22, 38]),
    8: (22, [(2, 38), (2, 39)], [6, 24, 42]), 9: (22, [(3, 36), (2, 37)], [6, 26, 46]), 10: (26, [(4, 43), (1, 44)], [6, 28, 50]),
}

_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i], _LOG[_x] = _x, _i
    _x = (_x << 1) ^ (0x11D if _x & 0x80 else 0)
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _correction(data: List[int], n: int) -> List[int]:
    """Остаток Рида — Соломона."""
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            nxt[j] ^= g
            if g:
                nxt[j + 1] ^= _EXP[_LOG[g] + i]
        gen = nxt
    rest = list(data) + [0] * n
    for i in range(len(data)):
        k = rest[i]
        if k:
            for j in range(1, len(gen)):
                if gen[j]:
                    rest[i + j] ^= _EXP[_LOG[gen[j]] + _LOG[k]]
    return rest[len(data):]


def _codewords(data: bytes, version: int) -> List[int]:
    ec, groups, _ = _VERSIONS[version]
    total = sum(n * size for n, size in groups)
    bits = "0100" + format(len(data), "08b" if version < 10 else "016b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, total * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    words += [pad[i % 2] for i in range(total - len(words))]
    blocks, at = [], 0
    for n, size in groups:
        for _ in range(n):
            blocks.append(words[at:at + size])
            at += size
    codes = [_correction(b, ec) for b in blocks]
    out = [b[i] for i in range(max(map(len, blocks))) for b in blocks if i < len(b)]
    return out + [c[i] for i in range(ec) for c in codes]


def _bch(value: int, bits: int, poly: int) -> int:
    v = value << bits
    while v.bit_length() > bits:
        v ^= poly << (v.bit_length() - poly.bit_length())
    return value << bits | v


_MASKS = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0,
          lambda r, c: (r // 2 + c // 3) % 2 == 0, lambda r, c: r * c % 2 + r * c % 3 == 0,
          lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0, lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0]


def _draw(words: List[int], version: int, mask: int) -> List[List[int]]:
    size = version * 4 + 17
    m: List[List[Optional[int]]] = [[None] * size for _ in range(size)]

    def finder(r: int, c: int) -> None:
        for y in range(-1, 8):
            for x in range(-1, 8):
                if 0 <= r + y < size and 0 <= c + x < size:
                    ring = max(abs(y - 3), abs(x - 3))
                    m[r + y][c + x] = int(ring != 2 and ring != 4)
    finder(0, 0)
    finder(0, size - 7)
    finder(size - 7, 0)
    for i in range(8, size - 8):
        m[6][i] = m[i][6] = int(i % 2 == 0)
    centers = _VERSIONS[version][2]
    last = centers[-1] if centers else 0
    for r in centers:
        for c in centers:
            if (r, c) not in ((6, 6), (6, last), (last, 6)):      # узор ложится поверх синхрополос, но не на угловые метки
                for y in range(-2, 3):
                    for x in range(-2, 3):
                        m[r + y][c + x] = int(max(abs(y), abs(x)) != 1)
    fmt = _bch(0b00 << 3 | mask, 10, 0x537) ^ 0x5412          # 00 — уровень M
    for i in range(15):
        bit = fmt >> i & 1
        a = i if i < 6 else i + 1 if i < 8 else size - 15 + i
        m[a][8] = bit
        b = size - 1 - i if i < 8 else 15 - i if i < 9 else 14 - i
        m[8][b] = bit
    m[size - 8][8] = 1
    if version >= 7:
        ver = _bch(version, 12, 0x1F25)
        for i in range(18):
            r, c = i // 3, size - 11 + i % 3
            m[r][c] = m[c][r] = ver >> i & 1
    bits = "".join(format(w, "08b") for w in words)
    at, up = 0, True
    for right in range(size - 1, 0, -2):
        if right <= 6:
            right -= 1
        for step in range(size):
            r = size - 1 - step if up else step
            for c in (right, right - 1):
                if m[r][c] is None:
                    v = int(bits[at]) if at < len(bits) else 0
                    at += 1
                    m[r][c] = v ^ int(_MASKS[mask](r, c))
        up = not up
    return m                                                  # type: ignore[return-value]


def _penalty(m: List[List[int]]) -> int:
    size, score = len(m), 0
    lines = ["".join(map(str, row)) for row in m]
    lines += ["".join(str(m[r][c]) for r in range(size)) for c in range(size)]
    for s in lines:
        run, last = 0, ""
        for ch in s + "x":
            if ch == last:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run, last = 1, ch
        for pattern in ("10111010000", "00001011101"):
            at = s.find(pattern)
            while at >= 0:
                score += 40
                at = s.find(pattern, at + 1)
    for r in range(size - 1):
        for c in range(size - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3
    dark = sum(map(sum, m)) * 100 / (size * size)
    return score + int(abs(dark - 50) // 5) * 10


def encode(text: str, mask: Optional[int] = None) -> List[str]:
    data = text.encode("utf-8")
    for version, (_, groups, _) in _VERSIONS.items():
        if len(data) + (2 if version < 10 else 3) <= sum(n * size for n, size in groups):
            break
    else:
        raise ValueError("текст не помещается в QR-код")
    words = _codewords(data, version)
    if mask is None:
        best = min((_draw(words, version, k) for k in range(8)), key=_penalty)
    else:
        best = _draw(words, version, mask)
    return ["".join(map(str, row)) for row in best]
