#!/usr/bin/env python3
"""
collector.py - look up the last known position of each ship in ships.yaml via Pelyr's HTTPS API.

    export PELYR_API_KEY=pk_...        # free key from dashboard.pelyr.com (needs the "https" capability)
    python3 collector.py               # updates positions.json

Uses GET /v1/vessels/search?mmsi=...  which returns the live position if the ship was heard in the last
hour, otherwise its last known position from the past 30 days (position.live = false).
Free plan limit: 2 requests per minute, so lookups are spaced ~31 s apart (8 ships = ~4 minutes).

NOTE: written from Pelyr's documentation, NOT yet run against the real API. The first real run is the
experiment: how many of your ships does Pelyr know about?
Data licence (Free plan = non-commercial use, credit "AIS data from Pelyr (pelyr.com)"): pelyr.com/pelyr-data-license
"""
import datetime, json, os, sys, time, urllib.error, urllib.request
import yaml

BASE = "https://api.pelyr.com/v1/vessels/search"
GAP_SECONDS = float(os.environ.get("PELYR_GAP", "31"))     # stay under 2 requests / minute
OUT = "positions.json"


def fetch(mmsi, key):
    req = urllib.request.Request(f"{BASE}?mmsi={mmsi}",
                                 headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


CLASS_LENGTH = {"carrier": 280, "destroyer": 152, "frigate": 133}   # rough metres per class


def expected_length(ship_type):
    t = (ship_type or "").lower()
    return next((v for k, v in CLASS_LENGTH.items() if k in t), None)


def identity_ok(ship, record):
    """Is this MMSI really that ship? Pelyr's registry knows the name and size it transmits."""
    reg = record.get("registry") or {}
    name, length = (reg.get("name") or ""), reg.get("length")
    if ship["name"].upper() in name.upper():
        return True, f"name matches '{name}'"
    exp = expected_length(ship.get("type"))
    if exp and length and abs(length - exp) / exp <= 0.12:
        return True, f"size fits the class ({length} m; name '{name}' is generic)"
    return False, f"REJECTED: Pelyr says this MMSI is '{name}' ({length} m), not {ship['name']}"


def parse_ts(ts):
    return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def lookup(mmsi, key, ship):
    """Returns (position dict or None, note). Raises SystemExit on key problems."""
    for attempt in (1, 2):
        try:
            data = fetch(mmsi, key)
            break
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 1:                  # rate limited: wait as told, retry once
                time.sleep(int(e.headers.get("Retry-After", "60")) + 1)
                continue
            if e.code in (401, 403):
                sys.exit(f"Pelyr refused the key (HTTP {e.code}). Check the PELYR_API_KEY secret and that the key has the 'https' capability.")
            return None, f"HTTP {e.code}"
        except Exception as e:
            return None, f"request failed: {e}"
    results = data.get("results", [])
    if not results:
        return None, "not known to Pelyr"
    if os.environ.get("PELYR_VERBOSE"):
        print("   record:", json.dumps({k: v for k, v in results[0].items() if k != "position"})[:300])
    ok, why = identity_ok(ship, results[0])
    if not ok:
        return "REJECT", why
    pos = results[0].get("position")
    if not pos or pos.get("lat") is None or pos.get("lon") is None:
        return None, "no position in the last 30 days"
    if pos.get("plausibility") == "low":
        return None, f"position rejected as implausible {pos.get('flags')}"
    return {"lat": pos["lat"], "lon": pos["lon"], "heard_at": int(parse_ts(pos["ts"])),
            "live": bool(pos.get("live"))}, ("live" if pos.get("live") else "last known") + f" ({why})"


def main():
    key = os.environ.get("PELYR_API_KEY") or sys.exit("Set PELYR_API_KEY first.")
    ships = yaml.safe_load(open("ships.yaml"))["ships"]
    todo = [(str(s["mmsi"]), s) for s in ships if s.get("mmsi") and not s.get("classified")]
    if not todo:
        sys.exit("No MMSIs in ships.yaml yet.")

    old = json.load(open(OUT)) if os.path.exists(OUT) else {}
    found = 0
    for i, (mmsi, ship) in enumerate(todo):
        name = ship["name"]
        if i:
            time.sleep(GAP_SECONDS)
        pos, note = lookup(mmsi, key, ship)
        if pos == "REJECT":
            print(f"{name} ({mmsi}): {note}  -> ignoring this MMSI")
            old.pop(mmsi, None)                                  # also forget anything stored from it earlier
        elif pos:
            found += 1
            age_h = (time.time() - pos["heard_at"]) / 3600
            print(f"{name} ({mmsi}): {note}, {age_h:.1f} h old")
            if pos["heard_at"] >= old.get(mmsi, {}).get("heard_at", 0):    # never replace with older data
                old[mmsi] = pos
        else:
            print(f"{name} ({mmsi}): {note}")
    json.dump(old, open(OUT, "w"), indent=2)
    print(f"Found positions for {found} of {len(todo)} ships.")


if __name__ == "__main__":
    main()
