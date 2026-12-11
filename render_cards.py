#!/usr/bin/env python3
"""
render_cards.py - draw ship "cards" for a 250x122 e-ink screen.

Each card is a plain 1-bit image: a coastline map on the left, text on the right.
The ESP32 never has to draw anything clever; it just shows the finished bitmap.
That means you can redesign everything here, in Python, without touching Arduino.

Usage:
    python3 render_cards.py --demo            # 3 made-up demo cards + calibration card
    python3 render_cards.py --calibration     # only the calibration card
    python3 render_cards.py --demo --invert    # if black/white come out swapped on the panel
    python3 render_cards.py --demo --mirror    # if the picture comes out mirrored

Outputs (in ./out):
    preview_*.png   4x enlarged previews, to look at on your computer
    ship_cards.h    C arrays to paste next to your Arduino sketch
"""
import argparse
import json
import math
import os
import urllib.request

from PIL import Image, ImageDraw, ImageFont

W, H = 248, 122          # landscape card; width must be a multiple of 8 for Elecrow's EPD_ShowPicture
MAP_W = 122              # left-hand map panel is a square
OUT = "out"
DATA = "data"
LAND_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
            "master/geojson/ne_50m_land.geojson")

# ---------------------------------------------------------------- fonts ----
FONT_DIRS = ["/usr/share/fonts/truetype/dejavu/", "/usr/share/fonts/truetype/liberation/",
             "/Library/Fonts/", "/System/Library/Fonts/Supplemental/", "C:/Windows/Fonts/"]
BOLD = ["DejaVuSansMono-Bold.ttf", "LiberationMono-Bold.ttf", "Courier New Bold.ttf", "courbd.ttf"]
REG = ["DejaVuSansMono.ttf", "LiberationMono-Regular.ttf", "Courier New.ttf", "cour.ttf"]


def font(names, size):
    for d in FONT_DIRS:
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def fit(draw, text, names, max_w, start, minimum=8):
    """Largest font size (<= start) at which text fits in max_w pixels."""
    for size in range(start, minimum - 1, -1):
        f = font(names, size)
        if draw.textlength(text, font=f) <= max_w:
            return f
    return font(names, minimum)


# ------------------------------------------------------------ map data -----
_land = None


def load_land():
    """Natural Earth coastlines, downloaded once and cached in ./data."""
    global _land
    if _land is not None:
        return _land
    os.makedirs(DATA, exist_ok=True)
    path = os.path.join(DATA, "ne_50m_land.geojson")
    if not os.path.exists(path):
        print("Downloading coastline data (one-off, ~2 MB)...")
        urllib.request.urlretrieve(LAND_URL, path)
    with open(path) as f:
        gj = json.load(f)
    rings = []
    for feat in gj["features"]:
        g = feat["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            ring = poly[0]  # outer ring only
            lons = [p[0] for p in ring]
            lats = [p[1] for p in ring]
            rings.append((min(lons), min(lats), max(lons), max(lats), ring))
    _land = rings
    return rings


def project(lat, lon, lat0, lon0, km_per_px):
    """Simple local projection: good enough for a few thousand km around the ship."""
    x = (lon - lon0) * math.cos(math.radians(lat0)) * 111.32 / km_per_px
    y = -(lat - lat0) * 110.57 / km_per_px
    return x, y


def draw_map(lat, lon, span_km, marker):
    """Return a MAP_W x H 1-bit image centred on (lat, lon)."""
    img = Image.new("1", (MAP_W, H), 1)
    d = ImageDraw.Draw(img)
    km_per_px = span_km / MAP_W
    half_lon = (MAP_W / 2) * km_per_px / (111.32 * max(math.cos(math.radians(lat)), 0.2))
    half_lat = (H / 2) * km_per_px / 110.57
    for minx, miny, maxx, maxy, ring in load_land():
        if maxx < lon - half_lon or minx > lon + half_lon:
            continue
        if maxy < lat - half_lat or miny > lat + half_lat:
            continue
        pts = [project(p[1], p[0], lat, lon, km_per_px) for p in ring]
        pts = [(MAP_W / 2 + x, H / 2 + y) for x, y in pts]
        d.line(pts, fill=0, width=1)

    # faint 'tech' grid ticks around the edge
    for i in range(0, MAP_W, 20):
        d.line([(i, 0), (i, 3)], fill=0)
        d.line([(i, H - 4), (i, H - 1)], fill=0)
    for j in range(0, H, 20):
        d.line([(0, j), (3, j)], fill=0)
        d.line([(MAP_W - 4, j), (MAP_W - 1, j)], fill=0)

    cx, cy = MAP_W // 2, H // 2
    if marker == "fix":            # live position: filled dot + ring + crosshair
        d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], outline=0, fill=1)
        d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], outline=0)
        d.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=0)
        for a, b in [((cx - 15, cy), (cx - 11, cy)), ((cx + 11, cy), (cx + 15, cy)),
                     ((cx, cy - 15), (cx, cy - 11)), ((cx, cy + 11), (cx, cy + 15))]:
            d.line([a, b], fill=0)
    elif marker == "home":         # no live position: hollow dashed ring at home port
        d.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=1)   # clear the coastline underneath
        for ang in range(0, 360, 30):
            a = math.radians(ang)
            d.ellipse([cx + 9 * math.cos(a) - 1, cy + 9 * math.sin(a) - 1,
                       cx + 9 * math.cos(a) + 1, cy + 9 * math.sin(a) + 1], fill=0)
        d.line([(cx - 3, cy), (cx + 3, cy)], fill=0)
        d.line([(cx, cy - 3), (cx, cy + 3)], fill=0)

    # scale bar (bottom-left)
    bar_km = next(k for k in (10, 25, 50, 100, 200, 500, 1000, 2000) if k / km_per_px >= 18)
    bar_px = int(bar_km / km_per_px)
    f = font(REG, 9)
    d.rectangle([3, H - 23, max(bar_px, 48) + 8, H - 3], fill=1)   # white backing so the label is legible
    d.rectangle([5, H - 20, 5 + bar_px, H - 18], fill=0)
    d.text((5, H - 16), f"{bar_km} km", font=f, fill=0)
    return img


# --------------------------------------------------------- place names -----
PORTS = [  # (name, lat, lon): add more as you like. home_port in ships.yaml must match one of these.
    ("PORTSMOUTH", 50.80, -1.11), ("DEVONPORT", 50.38, -4.18), ("FASLANE", 56.07, -4.82),
    ("ROSYTH", 56.02, -3.43), ("GIBRALTAR", 36.14, -5.35), ("BAHRAIN", 26.21, 50.60),
    ("NORFOLK VA", 36.95, -76.30), ("MT PLEASANT FI", -51.82, -58.45), ("DUQM", 19.67, 57.70),
    ("SINGAPORE", 1.26, 103.82), ("DJIBOUTI", 11.60, 43.15), ("AKROTIRI", 34.58, 32.99),
    ("SYDNEY", -33.85, 151.20), ("FREMANTLE", -32.05, 115.74), ("DIEGO GARCIA", -7.31, 72.41),
]
SEAS = [  # (name, min_lat, max_lat, min_lon, max_lon): checked IN ORDER, so specific areas come first
    ("STRAIT OF HORMUZ", 25.5, 27.2, 55.5, 57.5), ("PERSIAN GULF", 23.0, 31.0, 47.0, 57.0),
    ("GULF OF OMAN", 22.0, 26.5, 56.0, 62.0), ("GULF OF ADEN", 10.0, 16.0, 43.0, 52.0),
    ("RED SEA", 12.0, 30.0, 32.0, 44.0), ("ENGLISH CHANNEL", 48.5, 51.2, -5.5, 2.0),
    ("IRISH SEA", 52.5, 55.0, -6.5, -3.0), ("CELTIC SEA", 49.0, 52.5, -11.0, -5.5),
    ("BAY OF BISCAY", 43.0, 48.5, -10.0, -1.0), ("NORTH SEA", 51.0, 61.0, -3.0, 9.0),
    ("BALTIC SEA", 53.5, 66.0, 9.0, 30.0), ("NORWEGIAN SEA", 61.0, 72.0, -12.0, 15.0),
    ("BARENTS SEA", 68.0, 80.0, 15.0, 55.0), ("BLACK SEA", 40.5, 47.5, 27.0, 42.0),
    ("MEDITERRANEAN", 30.0, 46.0, -6.0, 36.0), ("ARABIAN SEA", 5.0, 25.0, 55.0, 78.0),
    ("BAY OF BENGAL", 5.0, 22.0, 80.0, 95.0), ("STRAIT OF MALACCA", 1.0, 7.0, 98.0, 104.0),
    ("SOUTH CHINA SEA", 0.0, 23.0, 100.0, 121.0), ("EAST CHINA SEA", 24.0, 34.0, 119.0, 129.0),
    ("SEA OF JAPAN", 33.0, 52.0, 127.0, 142.0), ("PHILIPPINE SEA", 5.0, 30.0, 121.0, 140.0),
    ("CORAL SEA", -25.0, -10.0, 145.0, 165.0), ("TASMAN SEA", -48.0, -30.0, 150.0, 175.0),
    ("INDIAN OCEAN", -45.0, 25.0, 45.0, 120.0), ("CARIBBEAN", 8.0, 25.0, -90.0, -60.0),
    ("NORTH ATLANTIC", 0.0, 65.0, -60.0, -5.0), ("SOUTH ATLANTIC", -60.0, 0.0, -60.0, 15.0),
    ("WEST PACIFIC", -45.0, 60.0, 120.0, 180.0), ("EAST PACIFIC", -60.0, 60.0, -180.0, -80.0),
    ("SOUTHERN OCEAN", -90.0, -60.0, -180.0, 180.0),
]


def haversine_km(a, b, c, d):
    p = math.pi / 180
    h = (math.sin((c - a) * p / 2) ** 2 +
         math.cos(a * p) * math.cos(c * p) * math.sin((d - b) * p / 2) ** 2)
    return 12742 * math.asin(math.sqrt(h))


def place_name(lat, lon):
    best = min(PORTS, key=lambda p: haversine_km(lat, lon, p[1], p[2]))
    dist = haversine_km(lat, lon, best[1], best[2])
    if dist < 15:
        return f"AT {best[0]}"
    if dist < 120:
        return f"NEAR {best[0]}"
    for name, a, b, c, d in SEAS:
        if a <= lat <= b and c <= lon <= d:
            return name
    return "OPEN OCEAN"


def fmt_coord(lat, lon):
    return f"{abs(lat):05.2f}{'N' if lat >= 0 else 'S'} {abs(lon):05.2f}{'E' if lon >= 0 else 'W'}"


# ---------------------------------------------------------------- card -----
def render_card(ship):
    """ship: dict with name, prefix, pennant, type, status, lat, lon, status_text, span_km."""
    img = Image.new("1", (W, H), 1)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"  # no anti-aliasing: crisp pixels on e-ink

    img.paste(draw_map(ship["lat"], ship["lon"], ship.get("span_km", 1500), ship["marker"]), (0, 0))
    d.rectangle([0, 0, MAP_W - 1, H - 1], outline=0)          # map frame
    d.line([(MAP_W + 1, 0), (MAP_W + 1, H)], fill=0)           # divider

    x0, x1 = MAP_W + 6, W - 3
    tw = x1 - x0

    # header: prefix + pennant number, with rule
    head = f"{ship['prefix']}  {ship['pennant']}"
    d.text((x0, 3), head, font=font(REG, 10), fill=0)
    d.line([(x0, 17), (x1, 17)], fill=0)

    # name (auto-shrinks to fit)
    d.text((x0, 20), ship["name"], font=fit(d, ship["name"], BOLD, tw, 22, 11), fill=0)

    # type (wraps to two lines if needed)
    ft = font(REG, 10)
    words, lines, cur = ship["type"].upper().split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=ft) <= tw:
            cur = t
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    y = 46
    for line in lines[:2]:
        d.text((x0, y), line, font=ft, fill=0)
        y += 12

    # position block
    d.line([(x0, 72), (x1, 72)], fill=0)
    if ship["marker"] == "fix":
        d.text((x0, 74), fmt_coord(ship["lat"], ship["lon"]), font=fit(d, "00.00N 000.00W", REG, tw, 11, 8), fill=0)
        d.text((x0, 86), place_name(ship["lat"], ship["lon"]), font=font(BOLD, 10), fill=0)
    elif ship["marker"] == "home":
        d.text((x0, 74), ship.get("unknown_text", "POSITION UNKNOWN"), font=fit(d, ship.get("unknown_text", "POSITION UNKNOWN"), BOLD, tw, 10, 8), fill=0)
        d.text((x0, 86), "HOME: " + ship["home_port"].upper(), font=font(REG, 10), fill=0)
    d.text((x0, 98), ship["status_text"].upper(), font=font(REG, 9), fill=0)
    return img


def render_calibration():
    """Card for checking rotation/inversion on the real panel."""
    img = Image.new("1", (W, H), 1)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"
    d.rectangle([0, 0, W - 1, H - 1], outline=0)
    d.rectangle([3, 3, 40, 24], fill=0)                       # solid block: TOP-LEFT corner
    d.text((48, 6), "TOP-LEFT IS THE BLACK BLOCK", font=font(BOLD, 11), fill=0)
    d.text((10, 40), "If this is readable and the", font=font(REG, 12), fill=0)
    d.text((10, 56), "block is top-left: perfect.", font=font(REG, 12), fill=0)
    d.text((10, 80), "Wrong way up / mirrored?", font=font(REG, 12), fill=0)
    d.text((10, 96), "Change --invert / --mirror.", font=font(REG, 12), fill=0)
    return img


# ------------------------------------------------------- page 2: facts + diagram -----
# Side-view silhouettes in a 100-wide box: x runs stern (0) to bow (100), y is height above the waterline.
SIL = {
    "carrier": dict(
        polys=[[(4, 0), (0, 8), (0, 11), (86, 11), (93, 12.5), (100, 16), (99.5, 9), (95, 0)],   # hull + ski-jump
               [(58, 11), (58, 19), (61, 24), (69, 24), (70, 19), (70, 11)],                    # forward island
               [(32, 11), (32, 16), (34, 20), (42, 20), (44, 16), (44, 11)]],                   # aft island
        rects=[(63, 24, 64.6, 29), (37, 20, 38.6, 25)]),
    "destroyer": dict(
        polys=[[(5, 0), (0, 6), (0, 8), (80, 8), (90, 9.5), (100, 11.5), (97, 5), (91, 0)],
               [(52, 8), (52, 14), (56, 16), (74, 16), (77, 14), (77, 8)],
               [(18, 8), (18, 12), (21, 13), (37, 13), (39, 12), (39, 8)],
               [(42, 8), (43, 13), (49, 13), (50, 8)]],
        rects=[(63, 16, 65, 23), (84, 8, 89.5, 11)], ellipses=[(59, 22, 69, 28)],
        lines=[((89.5, 10), (96, 10.5))]),
    "frigate": dict(
        polys=[[(4, 0), (0, 6), (0, 8), (82, 8), (92, 9), (99, 11), (96, 5), (91, 0)],
               [(64, 8), (64, 14), (67, 16), (78, 16), (80, 14), (80, 8)],
               [(46, 8), (47, 15), (58, 15), (59, 8)],
               [(18, 8), (18, 13), (21, 14), (40, 14), (42, 13), (42, 8)]],
        rects=[(70, 16, 71.6, 23), (86, 8, 91, 11)], lines=[((91, 10), (97, 10.5))]),
    "attack_sub": dict(
        ellipses=[(2, 1, 98, 13)],
        polys=[[(58, 12), (59, 21), (68, 21), (70, 12)], [(6, 12), (2, 18), (11, 12)], [(6, 2), (2, -4), (11, 2)]]),
    "missile_sub": dict(
        ellipses=[(1, 0, 99, 14)],
        polys=[[(26, 13), (30, 17), (62, 17), (66, 13)], [(70, 13), (71, 23), (82, 23), (84, 13)],
               [(5, 13), (1, 19), (10, 13)], [(5, 1), (1, -5), (10, 1)]]),
}


def silhouette_from_type(ship_type):
    t = (ship_type or "").lower()
    for key, kind in (("carrier", "carrier"), ("destroyer", "destroyer"), ("frigate", "frigate"),
                      ("hunter", "attack_sub"), ("ballistic", "missile_sub")):
        if key in t:
            return kind
    return "frigate"


def draw_silhouette(d, kind, ox, base, s=1.0):
    spec = SIL[kind]
    P = lambda x, y: (ox + x * s, base - y * s)
    for poly in spec.get("polys", []):
        d.polygon([P(*p) for p in poly], fill=0)
    for r in spec.get("rects", []):
        a, b = P(r[0], r[3]), P(r[2], r[1])
        d.rectangle([a[0], a[1], b[0], b[1]], fill=0)
    for e in spec.get("ellipses", []):
        a, b = P(e[0], e[3]), P(e[2], e[1])
        d.ellipse([a[0], a[1], b[0], b[1]], fill=0)
    for a, b in spec.get("lines", []):
        d.line([P(*a), P(*b)], fill=0, width=1)


def render_page2(info):
    """info: prefix, pennant, title, subtitle, silhouette, length_m, stats [(label,value)], key."""
    img = Image.new("1", (W, H), 1)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"
    d.rectangle([0, 0, MAP_W - 1, H - 1], outline=0)
    d.line([(MAP_W + 1, 0), (MAP_W + 1, H)], fill=0)
    for i in range(0, MAP_W, 20):                                   # same 'tech' ticks as the map
        d.line([(i, 0), (i, 3)], fill=0)
        d.line([(i, H - 4), (i, H - 1)], fill=0)
    d.text((6, 6), "SIDE VIEW", font=font(REG, 9), fill=0)

    ox, base = 11, 62
    draw_silhouette(d, info["silhouette"], ox, base)
    for x in range(6, MAP_W - 6, 4):                                # waterline
        d.point((x, base))
        d.point((x + 1, base))
    for x in range(10, MAP_W - 10, 12):                             # ripples
        d.line([(x, base + 4), (x + 5, base + 4)], fill=0)
    if info.get("length_m"):                                        # length marker
        y = base + 24
        d.line([(ox, y), (ox + 100, y)], fill=0)
        for x in (ox, ox + 100):
            d.line([(x, y - 4), (x, y + 4)], fill=0)
        d.line([(ox, y), (ox + 4, y - 2)], fill=0)
        d.line([(ox, y), (ox + 4, y + 2)], fill=0)
        d.line([(ox + 100, y), (ox + 96, y - 2)], fill=0)
        d.line([(ox + 100, y), (ox + 96, y + 2)], fill=0)
        label = f"{info['length_m']} m"
        f = font(BOLD, 10)
        tw = d.textlength(label, font=f)
        d.rectangle([MAP_W / 2 - tw / 2 - 3, y - 6, MAP_W / 2 + tw / 2 + 3, y + 6], fill=1)
        d.text((MAP_W / 2 - tw / 2, y - 6), label, font=f, fill=0)

    x0, x1 = MAP_W + 6, W - 3
    tw = x1 - x0
    d.text((x0, 3), f"{info['prefix']}  {info['pennant']}", font=font(REG, 10), fill=0)
    d.line([(x0, 17), (x1, 17)], fill=0)
    d.text((x0, 20), info["title"], font=fit(d, info["title"], BOLD, tw, 20, 10), fill=0)
    if info.get("subtitle"):
        d.text((x0, 42), info["subtitle"], font=fit(d, info["subtitle"], REG, tw, 10, 8), fill=0)
    d.line([(x0, 56), (x1, 56)], fill=0)
    y = 60
    fr = font(REG, 10)
    for label, value in info.get("stats", [])[:3]:                  # length is already in the diagram
        d.text((x0, y), label, font=fr, fill=0)
        d.text((x1 - d.textlength(value, font=fr), y), value, font=fr, fill=0)
        y += 12
    if info.get("key"):                                             # the one interesting thing it carries
        d.text((x0, 98), info["key"], font=fit(d, info["key"], BOLD, tw, 10, 8), fill=0)
    return img


# -------------------------------------------------------------- export -----
def to_elecrow_bytes(img, invert, mirror):
    """Landscape 248x122 image -> bytes for Elecrow's EPD_ShowPicture(0,0,248,122,data,BLACK).

    Horizontal scan, 8 pixels per byte, most significant bit first, 31 bytes per row.
    Default: a SET bit = a black pixel. Use --invert / --mirror if the calibration card
    comes out wrong on the real screen.
    """
    if mirror:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    px = img.load()
    out = bytearray()
    for y in range(H):
        for xb in range(W // 8):
            b = 0
            for bit in range(8):
                black = px[xb * 8 + bit, y] == 0
                if invert:
                    black = not black
                b = (b << 1) | (1 if black else 0)
            out.append(b)
    return bytes(out)


def write_bin_v2(ships, invert, mirror):
    """cards.bin v2 = 'SHI2' + ships(1) + pages(1) + unix time(4) + [ship0 page1, ship0 page2, ship1 page1, ...]."""
    import time
    pages = len(ships[0][1])
    assert all(len(p) == pages for _, p in ships) and 1 <= pages <= 2
    payload = b"".join(to_elecrow_bytes(img, invert, mirror) for _, imgs in ships for img in imgs)
    blob = b"SHI2" + bytes([len(ships), pages]) + int(time.time()).to_bytes(4, "little") + payload
    with open(os.path.join(OUT, "cards.bin"), "wb") as f:
        f.write(blob)
    return len(ships), pages, len(blob)


def write_header(cards, invert, mirror):
    lines = ["// Generated by render_cards.py - do not edit by hand.",
             f"// layout=elecrow {W}x{H} invert={invert} mirror={mirror}", "#pragma once", "#include <Arduino.h>", ""]
    for i, (name, img) in enumerate(cards):
        data = to_elecrow_bytes(img, invert, mirror)
        lines.append(f"// {name}  ({len(data)} bytes)")
        lines.append(f"const unsigned char card_{i}[{len(data)}] PROGMEM = {{")
        for j in range(0, len(data), 16):
            lines.append("  " + ",".join(f"0x{b:02X}" for b in data[j:j + 16]) + ",")
        lines.append("};\n")
    lines.append(f"const int CARD_COUNT = {len(cards)};")
    lines.append("const unsigned char* const CARDS[] = {" + ", ".join(f"card_{i}" for i in range(len(cards))) + "};")
    lines.append("const char* const CARD_NAMES[] = {" + ", ".join(f'"{n}"' for n, _ in cards) + "};")
    with open(os.path.join(OUT, "ship_cards.h"), "w") as f:
        f.write("\n".join(lines) + "\n")


def write_bin(cards, invert, mirror):
    """cards.bin = 'SHIP' + count(1) + unix time(4, little-endian) + count x 3782 bytes. The ESP32 downloads this."""
    import time
    ships = [(n, i) for n, i in cards if n != "calibration"]
    payload = b"".join(to_elecrow_bytes(i, invert, mirror) for _, i in ships)
    blob = b"SHIP" + bytes([len(ships)]) + int(time.time()).to_bytes(4, "little") + payload
    with open(os.path.join(OUT, "cards.bin"), "wb") as f:
        f.write(blob)
    return len(ships), len(blob)


# ----------------------------------------------------------------- demo ----
# MADE-UP positions, purely to test the layout. Not real data.
DEMO = [
    dict(name="QUEEN ELIZABETH", prefix="HMS", pennant="R08", type="Aircraft carrier",
         marker="fix", lat=48.20, lon=-6.80, status_text="AIS fix: 2h ago", span_km=1500),
    dict(name="DRAGON", prefix="HMS", pennant="D35", type="Air defence destroyer",
         marker="home", lat=50.80, lon=-1.11, home_port="Portsmouth", status_text="Transponder dark", span_km=600),
    dict(name="VANGUARD", prefix="HMS", pennant="S28", type="Ballistic missile submarine",
         marker="home", lat=56.07, lon=-4.82, home_port="Faslane", unknown_text="LOCATION CLASSIFIED",
         status_text="The silent service", span_km=600),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--calibration", action="store_true")
    ap.add_argument("--no-cal", action="store_true", help="leave the calibration card out of ship_cards.h")
    ap.add_argument("--invert", action="store_true", help="swap black and white in the exported data")
    ap.add_argument("--mirror", action="store_true", help="flip the exported image left-right")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    cards = [] if a.no_cal else [("calibration", render_calibration())]
    if a.demo:
        cards += [(s["name"].title(), render_card(s)) for s in DEMO]
    for name, img in cards:
        big = img.resize((W * 4, H * 4), Image.NEAREST)
        big.save(os.path.join(OUT, f"preview_{name.lower().replace(' ', '_')}.png"))
    write_header(cards, a.invert, a.mirror)
    n, size = write_bin(cards, a.invert, a.mirror)
    print(f"Wrote ship_cards.h and cards.bin ({n} ships, {size} bytes) to ./{OUT}/")


if __name__ == "__main__":
    main()
