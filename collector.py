#!/usr/bin/env python3
"""
collector.py - listen to AISstream for a short while and remember the latest position of each ship.

    pip install websockets pyyaml
    export AISSTREAM_API_KEY=your_key      # free from https://aisstream.io
    python3 collector.py                   # listens ~90 s, updates positions.json

NOTE: written from AISstream's documented message format but NOT yet tested with a real key.
The first run is itself the experiment: how many of your ships does it actually hear?
"""
import asyncio, json, os, sys, time
import websockets, yaml

LISTEN_SECONDS = 90
OUT = "positions.json"


async def listen(key, mmsis):
    seen = {}
    sub = {
        "APIKey": key,                                    # key goes inside the message, not a header
        "BoundingBoxes": [[[-90, -180], [90, 180]]],      # whole world; the MMSI filter does the narrowing
        "FiltersShipMMSI": [str(m) for m in mmsis],
        "FilterMessageTypes": ["PositionReport"],
    }
    async with websockets.connect("wss://stream.aisstream.io/v0/stream") as ws:
        await ws.send(json.dumps(sub))                    # must happen within 3 s of connecting
        end = time.time() + LISTEN_SECONDS
        while time.time() < end:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=end - time.time())
            except asyncio.TimeoutError:
                break
            msg = json.loads(raw)
            if "error" in msg:
                sys.exit(f"AISstream error: {msg['error']}")
            meta = msg.get("MetaData", {})
            mmsi = str(meta.get("MMSI"))
            seen[mmsi] = {"lat": meta["latitude"], "lon": meta["longitude"],
                          "time_utc": meta.get("time_utc"), "heard_at": int(time.time())}
            print("heard", mmsi, meta.get("ShipName", "").strip(), meta["latitude"], meta["longitude"])
    return seen


def main():
    key = os.environ.get("AISSTREAM_API_KEY") or sys.exit("Set AISSTREAM_API_KEY first.")
    ships = yaml.safe_load(open("ships.yaml"))["ships"]
    mmsis = [s["mmsi"] for s in ships if s.get("mmsi") and not s.get("classified")]
    if not mmsis:
        sys.exit("No MMSIs in ships.yaml yet.")

    old = json.load(open(OUT)) if os.path.exists(OUT) else {}   # keep last-known positions between runs
    new = asyncio.run(listen(key, mmsis))
    old.update(new)
    json.dump(old, open(OUT, "w"), indent=2)
    print(f"Heard {len(new)} of {len(mmsis)} ships this run; {len(old)} remembered in total.")


if __name__ == "__main__":
    main()
