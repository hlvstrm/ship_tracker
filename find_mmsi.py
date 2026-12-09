#!/usr/bin/env python3
"""
find_mmsi.py - ask Pelyr which UK warships it actually knows, to find the right MMSIs.

    PELYR_API_KEY=pk_... python3 find_mmsi.py

For every ship in ships.yaml that has no usable position yet, it searches Pelyr by name
("WARSHIP <NAME>", "HMS <NAME>"), then lists every British military vessel Pelyr has under
generic names, sorted by length: Type 45 destroyers are ~152 m, Type 23 frigates ~133 m,
the carriers ~280 m. Nothing is written: you read the log and copy MMSIs into ships.yaml.
Free plan = 2 requests a minute, so this takes about 10 minutes.
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
import yaml
from collector import expected_length

BASE = "https://api.pelyr.com/v1/vessels/search"
GAP = float(os.environ.get("PELYR_GAP", "31"))


def search(name, key):
    url = f"{BASE}?name={urllib.parse.quote(name)}&max=25"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r).get("results", [])
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 1:
                time.sleep(int(e.headers.get("Retry-After", "60")) + 1)
                continue
            if e.code in (401, 403):
                sys.exit(f"Pelyr refused the key (HTTP {e.code}).")
            print(f"   search '{name}' failed: HTTP {e.code}")
            return []
        except Exception as e:
            print(f"   search '{name}' failed: {e}")
            return []
    return []


def describe(r):
    reg, pos = r.get("registry") or {}, r.get("position") or {}
    seen = pos.get("ts", "no position in 30 days")
    return (f"{r['mmsi']}  {reg.get('name')!r:28} {str(reg.get('length')):>4} m  type {reg.get('type')}"
            f"  position: {seen}{' (live)' if pos.get('live') else ''}")


def is_british_military(r):
    return r.get("flag_country") == "GB" and (r.get("registry") or {}).get("type") == 35


def main():
    key = os.environ.get("PELYR_API_KEY") or sys.exit("Set PELYR_API_KEY first.")
    ships = yaml.safe_load(open("ships.yaml"))["ships"]
    positions = json.load(open("positions.json")) if os.path.exists("positions.json") else {}
    used = {str(s["mmsi"]) for s in ships if s.get("mmsi")}
    missing = [s for s in ships if not s.get("classified") and not (s.get("mmsi") and str(s["mmsi"]) in positions)]
    calls = 0

    def go(q):
        nonlocal calls
        if calls:
            time.sleep(GAP)
        calls += 1
        return search(q, key)

    for s in missing:
        exp = expected_length(s.get("type"))
        print(f"\n== {s['name']} ({s['pennant']}, {s['type']}; expect ~{exp} m) ==")
        found = {}
        for q in (f"WARSHIP {s['name']}", f"HMS {s['name']}"):
            for r in go(q):
                if is_british_military(r) or s["name"].upper() in ((r.get("registry") or {}).get("name") or "").upper():
                    found[r["mmsi"]] = r
        if not found:
            print("   nothing found under this name")
        for r in found.values():
            print("  ", describe(r), "<- already in ships.yaml" if str(r["mmsi"]) in used else "")

    print("\n== British military vessels under generic names (match by LENGTH: Type 45 ~152 m, Type 23 ~133 m) ==")
    generic = {}
    for q in ("BRITISH WARSHIP", "WARSHIP", "HMS"):
        for r in go(q):
            if is_british_military(r) and str(r["mmsi"]) not in used:
                generic[r["mmsi"]] = r
    for r in sorted(generic.values(), key=lambda r: -((r.get("registry") or {}).get("length") or 0)):
        print("  ", describe(r))
    print("\nCopy any MMSI you trust into ships.yaml. Type 45s share identical sizes, so a generic name alone")
    print("cannot say WHICH destroyer it is: confirm against a second source before adding.")


if __name__ == "__main__":
    main()
