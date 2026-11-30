"""Download and validate official NYISO hourly zonal price files."""
from __future__ import annotations
import argparse
import csv
import hashlib
import io
import json
import math
import urllib.request
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = "https://mis.nyiso.com/public/csv"
START, END = date(2024, 11, 1), date(2026, 6, 30)
ZONES = {"N.Y.C.": 61761, "CAPITL": 61757}
FEEDS = ("damlbmp", "rtlbmp")


def dates(start, end):
    return (start + timedelta(days=i) for i in range((end - start).days + 1))


def acquire(path, month, feed, expected, download):
    url = f"{BASE}/{feed}/{month}01{feed}_zone_csv.zip"
    file = path / f"{month}-{feed}.zip"
    if not file.exists():
        if not download:
            raise FileNotFoundError(f"{file}. Run with --download.")
        with urllib.request.urlopen(url, timeout=30) as r:
            content = r.read()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f"Published archive differs from pinned data: {url}")
        file.write_bytes(content)
    if hashlib.sha256(file.read_bytes()).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {file}")
    return file


def parse(path, month, feed):
    out = defaultdict(list)
    with zipfile.ZipFile(path) as z:
        expected = {f"{d:%Y%m%d}{feed}_zone.csv" for d in dates(START, END)
                    if d.strftime("%Y%m") == month}
        if len(z.namelist()) != len(expected) or set(z.namelist()) != expected:
            raise ValueError(f"Missing, extra or duplicate daily files: {path}")
        for name in sorted(expected):
            with z.open(name) as f:
                for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                    zone = row["Name"]
                    if zone not in ZONES:
                        continue
                    stamp = datetime.strptime(row["Time Stamp"], "%m/%d/%Y %H:%M")
                    price = float(row["LBMP ($/MWHr)"])
                    if (int(row["PTID"]) != ZONES[zone] or stamp.strftime("%Y%m%d") != name[:8]
                            or stamp.minute != 0 or not math.isfinite(price)):
                        raise ValueError(f"Invalid zone, timestamp or price: {row}")
                    out[zone, stamp.date()].append((stamp.hour, price))
    return out


def load(path, *, download=False):
    months = sorted({d.strftime("%Y%m") for d in dates(START, END)})
    pins = json.loads(Path(__file__).with_name("archive-sha256.json").read_text())
    jobs = [(m, f) for m in months for f in FEEDS]
    path.mkdir(parents=True, exist_ok=True)

    def run(job):
        month, feed = job
        file = acquire(path, month, feed, pins[f"{month}-{feed}"], download)
        return feed, parse(file, month, feed)

    by_feed = {f: {} for f in FEEDS}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for feed, rows in pool.map(run, jobs):
            if by_feed[feed].keys() & rows.keys():
                raise ValueError("Duplicate archive day")
            by_feed[feed].update(rows)
    valid = {z: {} for z in ZONES}
    excluded = []
    for day in dates(START, END):
        bad = {}
        for zone in ZONES:
            a, b = [by_feed[f].get((zone, day), []) for f in FEEDS]
            if [h for h, _ in a] != list(range(24)) or [h for h, _ in b] != list(range(24)):
                bad[zone] = [len(a), len(b)]
            else:
                valid[zone][day] = ([p for _, p in a], [p for _, p in b])
        if bad:
            excluded.append({"date": str(day), "hour_counts_da_rt": bad})
    return valid, excluded


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=Path("data"))
    p.add_argument("--download", action="store_true")
    a = p.parse_args()
    rows, skipped = load(a.data, download=a.download)
    print(json.dumps({"valid_days": {k: len(v) for k, v in rows.items()}, "excluded": skipped}, indent=2))
