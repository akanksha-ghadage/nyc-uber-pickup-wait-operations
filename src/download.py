"""Download and verify the original TLC January 2025 inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
CDN = "https://d37ci6vzurychx.cloudfront.net"
SOURCES = {
    "fhvhv_tripdata_2025-01.parquet": f"{CDN}/trip-data/fhvhv_tripdata_2025-01.parquet",
    "taxi_zone_lookup.csv": f"{CDN}/misc/taxi_zone_lookup.csv",
}


def checksum(stream, copy_to=None):
    sha256 = hashlib.sha256()
    size = 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        size += len(block)
        sha256.update(block)
        if copy_to is not None:
            copy_to.write(block)
    return {"bytes": size, "sha256": sha256.hexdigest()}


def download(name, url, directory, expected):
    target = directory / name
    if target.is_file():
        with target.open("rb") as stream:
            if checksum(stream) == expected:
                print(f"Verified existing {target}")
                return
    print(f"Downloading {name} ({expected['bytes']:,} bytes)", flush=True)
    scratch = None
    try:
        with NamedTemporaryFile(dir=directory, prefix=f".{name}.", suffix=".part", delete=False) as stream:
            scratch = Path(stream.name)
            with urlopen(url, timeout=60) as response:
                actual = checksum(response, copy_to=stream)
        if actual != expected:
            raise SystemExit(f"{name} differs from the recorded TLC snapshot. Expected {expected}, received {actual}.")
        scratch.replace(target)
        print(f"Saved and verified {target}")
    finally:
        if scratch:
            scratch.unlink(missing_ok=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input-dir", type=Path, default=ROOT / "raw")
    args = cli.parse_args()
    args.input_dir.mkdir(parents=True, exist_ok=True)
    expected = json.loads((ROOT / "data" / "analysis_summary.json").read_text(encoding="utf-8"))["sources"]
    for name, url in SOURCES.items():
        download(name, url, args.input_dir, expected[name])


if __name__ == "__main__":
    main()
