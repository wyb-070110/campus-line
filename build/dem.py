"""Free open elevation lookup from AWS Terrain Tiles (Mapzen Terrarium, zoom 12, ~30 m).
Pure Python (stdlib only: zlib + struct PNG decoder) so GitHub Actions needs no extra packages.
Tiles are cached in <cache_dir>/dem/z12_x_y.png; offline runs reuse cached tiles and fall back
to 0 m (flat) if a tile is missing and network is unavailable.
"""
import math, os, struct, urllib.request, zlib

Z = 12
URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"


def _latlon_to_tile_xy(lat, lon, z=Z):
    n = 1 << z
    x = (lon + 180.0) / 360.0 * n
    rad = math.radians(lat)
    y = (1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) / 2.0 * n
    return x, y


def _decode_png_rgb(data):
    """Minimal PNG decoder for 8-bit RGB/RGBA Terrarium tiles -> (w, h, bytes_rgb)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos = 8
    w = h = bd = ct = 0
    idat = bytearray()
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bd, ct = struct.unpack(">IIBB", chunk[:10])
            if bd != 8 or ct not in (2, 6):
                raise ValueError(f"unsupported PNG format bd={bd} ct={ct}")
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    bpp = 3 if ct == 2 else 4
    stride = w * bpp
    raw = zlib.decompress(bytes(idat))
    out = bytearray(h * stride)
    src = 0
    for row in range(h):
        flt = raw[src]
        src += 1
        ro = row * stride
        po = (row - 1) * stride
        if flt == 0:
            out[ro:ro + stride] = raw[src:src + stride]
        elif flt == 1:
            for i in range(stride):
                a = out[ro + i - bpp] if i >= bpp else 0
                out[ro + i] = (raw[src + i] + a) & 0xFF
        elif flt == 2:
            for i in range(stride):
                b = out[po + i] if row > 0 else 0
                out[ro + i] = (raw[src + i] + b) & 0xFF
        elif flt == 3:
            for i in range(stride):
                a = out[ro + i - bpp] if i >= bpp else 0
                b = out[po + i] if row > 0 else 0
                out[ro + i] = (raw[src + i] + ((a + b) >> 1)) & 0xFF
        elif flt == 4:
            for i in range(stride):
                a = out[ro + i - bpp] if i >= bpp else 0
                b = out[po + i] if row > 0 else 0
                c = out[po + i - bpp] if (row > 0 and i >= bpp) else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                out[ro + i] = (raw[src + i] + pr) & 0xFF
        else:
            raise ValueError(f"unsupported PNG filter {flt}")
        src += stride
    return w, h, bpp, bytes(out)


class DEM:
    def __init__(self, cache_dir, allow_fetch=True):
        self.dir = os.path.join(cache_dir, "dem")
        os.makedirs(self.dir, exist_ok=True)
        self.allow_fetch = allow_fetch
        self._tiles = {}

    def _get_tile(self, tx, ty):
        key = (tx, ty)
        if key in self._tiles:
            return self._tiles[key]
        path = os.path.join(self.dir, f"z{Z}_{tx}_{ty}.png")
        if not os.path.exists(path):
            if not self.allow_fetch:
                self._tiles[key] = None
                return None
            url = URL.format(z=Z, x=tx, y=ty)
            req = urllib.request.Request(url, headers={"User-Agent": "campus-line-builder"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    data = r.read()
                with open(path + ".part", "wb") as f:
                    f.write(data)
                os.replace(path + ".part", path)
            except Exception as e:
                print(f"dem fetch failed {tx},{ty}: {e}")
                self._tiles[key] = None
                return None
        try:
            tile = _decode_png_rgb(open(path, "rb").read())
        except Exception as e:
            print(f"dem decode failed {path}: {e}")
            tile = None
        self._tiles[key] = tile
        return tile

    def elev(self, lat, lon):
        """Return elevation in metres (bilinear interpolated), or 0.0 if unavailable."""
        fx, fy = _latlon_to_tile_xy(lat, lon)
        tx, ty = int(math.floor(fx)), int(math.floor(fy))
        tile = self._get_tile(tx, ty)
        if tile is None:
            return 0.0
        w, h, bpp, buf = tile
        px = (fx - tx) * (w - 1)
        py = (fy - ty) * (h - 1)
        x0 = max(0, min(w - 2, int(px)))
        y0 = max(0, min(h - 2, int(py)))
        dx, dy = px - x0, py - y0

        def h_at(x, y):
            i = (y * w + x) * bpp
            return buf[i] * 256.0 + buf[i + 1] + buf[i + 2] / 256.0 - 32768.0

        v00 = h_at(x0, y0)
        v10 = h_at(x0 + 1, y0)
        v01 = h_at(x0, y0 + 1)
        v11 = h_at(x0 + 1, y0 + 1)
        return (v00 * (1 - dx) * (1 - dy) + v10 * dx * (1 - dy)
                + v01 * (1 - dx) * dy + v11 * dx * dy)


def tobler_factor(dh, length):
    """Directional Tobler (1993) walking-cost multiplier relative to flat ground.
    s = dh / length (+ uphill, - downhill). Flat (s=0) -> 1.0; +5% -> 1.19; +8% -> 1.32; -5% -> 0.84.
    """
    if length <= 0.5:
        return 1.0
    s = max(-0.35, min(0.35, dh / length))
    return math.exp(3.5 * (abs(s + 0.05) - 0.05))
