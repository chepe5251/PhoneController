"""Iconos PNG/ICO generados en tiempo de ejecucion (sin archivos binarios en el repo)."""
import math
import struct
import zlib

_BG = (8, 10, 16)
_C1 = (56, 189, 248)   # cian
_C2 = (167, 139, 250)  # violeta


def _chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def _smooth(edge0, edge1, x):
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3 - 2 * t)


def make_png(size, maskable=False):
    """Aro de 300 grados con degradado (como los medidores del panel) sobre fondo oscuro."""
    c = (size - 1) / 2.0
    aa = 1.2 / size
    # radio del aro relativo al lado: mas pequeno en los iconos "maskable" (zona segura)
    r_out, r_in = (0.30, 0.215) if maskable else (0.36, 0.26)
    corner = 0.0 if maskable else 0.22
    gap = math.radians(60)  # hueco abajo
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        ny = (y - c) / size
        for x in range(size):
            nx = (x - c) / size
            # fondo: cuadrado redondeado (o completo si es maskable)
            if corner:
                qx = max(abs(nx) - (0.5 - corner), 0.0)
                qy = max(abs(ny) - (0.5 - corner), 0.0)
                dist = math.hypot(qx, qy) - corner
                bg_a = 1.0 - _smooth(-aa, aa, dist)
            else:
                bg_a = 1.0
            r, g, b = _BG
            d = math.hypot(nx, ny)
            ring = (1.0 - _smooth(r_out - aa, r_out + aa, d)) * _smooth(r_in - aa, r_in + aa, d)
            if ring > 0:
                ang = math.atan2(nx, ny)  # 0 abajo, positivo hacia la izquierda
                a = (ang + 2 * math.pi) % (2 * math.pi)
                if gap / 2 < a < 2 * math.pi - gap / 2:
                    t = (a - gap / 2) / (2 * math.pi - gap)
                    col = tuple(int(_C1[i] + (_C2[i] - _C1[i]) * t) for i in range(3))
                    r, g, b = (int(_BG[i] + (col[i] - _BG[i]) * ring) for i in range(3))
            dot = 1.0 - _smooth(0.06 - aa, 0.06 + aa, d)
            if dot > 0:
                r, g, b = (int(v + (245 - v) * dot) for v in (r, g, b))
            rows += bytes((r, g, b, int(255 * bg_a)))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + _chunk(b"IEND", b"")


def make_ico(sizes=(256, 48, 32, 16)):
    """ICO con imagenes PNG dentro (valido desde Windows Vista)."""
    images = [make_png(s) for s in sizes]
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    for size, data in zip(sizes, images):
        dim = 0 if size >= 256 else size
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return out + b"".join(images)
