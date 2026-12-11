#!/usr/bin/env python3
"""
build_cards.py - turn ships.yaml + positions.json into cards.bin (what the ESP32 downloads).

For each ship:
  * heard on AIS recently  -> map centred on its last position, "AIS fix: 3h ago"
  * not heard / sub / no MMSI -> map centred on its home port, honest "position unknown" wording
Also writes status.json (a tiny backend log). If it cannot build ANY card, it exits with an error
and leaves the old cards.bin untouched, so the device keeps showing the last good data.
"""
import datetime, json, os, sys, time
import yaml
import render_cards as rc

rc.OUT = os.environ.get("OUT_DIR", ".")      # where cards.bin / status.json go
MAX_FIX_AGE = 90 * 24 * 3600                 # old sightings are still interesting; beyond 90 days = silent


def age_str(sec):
    if sec < 3600:
        return "<1h ago"
    if sec < 48 * 3600:
        return f"{int(sec // 3600)}h ago"
    if sec < 45 * 86400:
        return f"{int(sec // 86400)}d ago"
    return f"{int(sec // (30 * 86400))}mo ago"


def home_coords(port):
    for name, lat, lon in rc.PORTS:
        if name == port.upper():
            return lat, lon
    raise ValueError(f"home_port '{port}' is not in PORTS in render_cards.py")


def valid_fix(fix):
    try:
        lat, lon = float(fix["lat"]), float(fix["lon"])
    except (KeyError, TypeError, ValueError):
        return False
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def card_for(ship, positions, now):
    card = dict(name=ship["name"].upper(), prefix=ship.get("prefix", "HMS"),
                pennant=ship["pennant"], type=ship["type"])
    mmsi = str(ship["mmsi"]) if ship.get("mmsi") else None
    fix = positions.get(mmsi) if (mmsi and not ship.get("classified")) else None
    if fix and valid_fix(fix) and now - fix.get("heard_at", 0) <= MAX_FIX_AGE:
        card.update(marker="fix", lat=float(fix["lat"]), lon=float(fix["lon"]),
                    status_text=("Broadcasting now" if now - fix["heard_at"] < 3 * 3600
                                 else "Last seen " + age_str(now - fix["heard_at"])),
                    span_km=ship.get("span_km", 1500))
        return card, True
    lat, lon = home_coords(ship["home_port"])
    card.update(marker="home", lat=lat, lon=lon, home_port=ship["home_port"], span_km=ship.get("span_km", 600))
    if ship.get("classified"):
        card.update(unknown_text="LOCATION CLASSIFIED", status_text=ship.get("note", "The silent service"))
    else:
        card.update(unknown_text="RADIO SILENT", status_text=ship.get("note", "No signal on record"))
    return card, False


def page2_for(ship, classes):
    """Facts page: side-view diagram + a few stats. Falls back to the ship's type if no class is given."""
    cls = classes.get(ship.get("class"), {})
    stats = []
    if cls.get("weight"):
        stats.append(("WEIGHT", str(cls["weight"])))
    if cls.get("speed"):
        stats.append(("SPEED", str(cls["speed"])))
    if ship.get("commissioned"):
        stats.append(("SINCE", str(ship["commissioned"])))
    return dict(prefix=ship.get("prefix", "HMS"), pennant=ship["pennant"],
                title=cls.get("title", ship["type"].upper()), subtitle=cls.get("subtitle", ""),
                silhouette=cls.get("silhouette") or rc.silhouette_from_type(ship["type"]),
                length_m=cls.get("length_m"), stats=stats, key=cls.get("key", ""))


def main():
    now = int(time.time())
    data = yaml.safe_load(open("ships.yaml"))
    ships, classes = data["ships"], data.get("classes", {})
    positions = json.load(open("positions.json")) if os.path.exists("positions.json") else {}
    os.makedirs(rc.OUT, exist_ok=True)

    cards, with_fix, skipped = [], 0, []
    for ship in ships:
        try:
            card, live = card_for(ship, positions, now)
            cards.append((card["name"], [rc.render_card(card), rc.render_page2(page2_for(ship, classes))]))
            with_fix += live
        except Exception as e:                       # one bad ship must not break the others
            skipped.append(f"{ship.get('name', '?')}: {e}")
            print("SKIPPED", skipped[-1], file=sys.stderr)

    if not cards:
        sys.exit("No cards could be built; leaving the old cards.bin in place.")
    n, pages, size = rc.write_bin_v2(cards, False, False)

    status = {"built_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
              "ships": n, "pages_per_ship": pages, "bytes": size, "ships_with_ais_fix": with_fix, "skipped": skipped}
    json.dump(status, open(os.path.join(rc.OUT, "status.json"), "w"), indent=2)
    print(f"Built {n} ships x {pages} pages ({with_fix} with a position), {len(skipped)} skipped, {size} bytes.")


if __name__ == "__main__":
    main()
