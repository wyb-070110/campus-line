"""Free open elevation lookup from AWS Terrain Tiles (Mapzen Terrarium, zoom 12, ~30 m).
Pure Python (stdlib only: zlib + struct PNG decoder) so GitHub Actions needs no extra packages.
Tiles are cached in <cache_dir>/dem/z12_x_y.png; a tile that is neither cached nor
downloadable stops the build.
"""
import math, os, struct, time, urllib.request, zlib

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
    def __init__(self, cache_dir):
        self.dir = os.path.join(cache_dir, "dem")
        os.makedirs(self.dir, exist_ok=True)
        self._tiles = {}

    def _get_tile(self, tx, ty):
        """One decoded tile. A tile that cannot be had stops the build: treating it as sea level
        would put a cliff along its edge and flatten every hill inside it."""
        key = (tx, ty)
        if key not in self._tiles:
            path = os.path.join(self.dir, f"z{Z}_{tx}_{ty}.png")
            if not os.path.exists(path):
                req = urllib.request.Request(URL.format(z=Z, x=tx, y=ty), headers={"User-Agent": "campus-line-builder"})
                for k in range(4):
                    try:
                        with urllib.request.urlopen(req, timeout=30) as r:
                            data = r.read()
                        break
                    except OSError as e:
                        print(f"elevation tile {tx},{ty}: {e}", flush=True)
                        if k == 3:
                            raise SystemExit(f"elevation tile {tx},{ty} could not be downloaded")
                        time.sleep(3 * (k + 1))
                _decode_png_rgb(data)   # never cache a broken file
                with open(path + ".part", "wb") as f:
                    f.write(data)
                os.replace(path + ".part", path)
            self._tiles[key] = _decode_png_rgb(open(path, "rb").read())
        return self._tiles[key]

    def elev(self, lat, lon):
        """Return elevation in metres (bilinear between pixel centres). Never below 0: the tiles hold the sea
        floor too, which would drop wharves and bridge ends into the harbour."""
        fx, fy = _latlon_to_tile_xy(lat, lon)
        tx, ty = int(math.floor(fx)), int(math.floor(fy))
        w, h, bpp, buf = self._get_tile(tx, ty)
        px = max(0.0, min(w - 1.0, (fx - tx) * w - 0.5))
        py = max(0.0, min(h - 1.0, (fy - ty) * h - 0.5))
        x0 = max(0, min(w - 2, int(px)))
        y0 = max(0, min(h - 2, int(py)))
        dx, dy = px - x0, py - y0

        def h_at(x, y):
            i = (y * w + x) * bpp
            return max(0.0, buf[i] * 256.0 + buf[i + 1] + buf[i + 2] / 256.0 - 32768.0)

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
