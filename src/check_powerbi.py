"""Check PBIP paths, visual bindings, embedded aggregates, and optionally PBIR schemas."""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import itertools
import json
import math
from pathlib import Path
import re
from urllib.request import urlopen
import zlib

from build_powerbi import MODEL, NAME, REPORT, ROOT, TABLES


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_aggregates(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def verify_schemas(project, cache):
    from jsonschema.validators import validator_for
    from referencing import Registry, Resource

    def retrieve(uri):
        prefix = "https://developer.microsoft.com/json-schemas/"
        if not uri.startswith(prefix):
            raise ValueError(f"Unexpected Microsoft schema URI: {uri}")
        path = cache / uri.removeprefix(prefix)
        if not path.exists():
            with urlopen(uri, timeout=25) as response:
                payload = response.read()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
        return Resource.from_contents(read_json(path))

    registry = Registry(retrieve=retrieve)
    total = 0
    for path in sorted(project.rglob("*")):
        if not path.is_file() or path.suffix not in {".json", ".pbip", ".pbir", ".pbism"}:
            continue
        definition = read_json(path)
        if "$schema" not in definition:
            continue
        schema = retrieve(definition["$schema"]).contents
        validator_for(schema)(schema, registry=registry).validate(definition)
        total += 1
    return total


def verify_project(root):
    data, project = root / "data", root / "power_bi"
    pbir = project / REPORT
    model = project / MODEL
    assert read_json(project / f"{NAME}.pbip")["artifacts"][0]["report"]["path"] == REPORT
    assert (pbir / read_json(pbir / "definition.pbir")["datasetReference"]["byPath"]["path"]).resolve() == model.resolve()
    definition = read_json(model / "model.bim")["model"]
    table_columns = {}
    table_measures = {}
    row_counts = {}
    snapshots = {}

    for table in definition["tables"]:
        name = table["name"]
        filename, specs = TABLES[name]
        table_columns[name] = {column["name"] for column in table["columns"]}
        table_measures[name] = {measure["name"] for measure in table["measures"]}
        packed_m = "\n".join(table["partitions"][0]["source"]["expression"])
        chunks = re.findall(r'^        "([A-Za-z0-9+/=]+)",?$', packed_m, re.MULTILINE)
        embedded = json.loads(zlib.decompress(base64.b64decode("".join(chunks)), -15))
        rows = read_aggregates(data / filename)
        expected = [[row[key] or None for key, *_ in specs] for row in rows]
        assert embedded == expected, f"Embedded data differ from SQL export for {name}"
        assert [column["name"] for column in table["columns"]] == [spec[1] for spec in specs]
        row_counts[name] = len(rows)
        snapshots[name] = rows

    def check_fields(obj):
        if isinstance(obj, list):
            for item in obj:
                check_fields(item)
        if not isinstance(obj, dict):
            return
        for kind, options in [("Measure", table_measures), ("Column", table_columns)]:
            if kind in obj:
                reference = obj[kind]
                entity = reference["Expression"]["SourceRef"]["Entity"]
                assert reference["Property"] in options[entity], reference
        for value in obj.values():
            check_fields(value)

    pages = pbir / "definition" / "pages"
    names = read_json(pages / "pages.json")["pageOrder"]
    visuals = []
    for name in names:
        page = read_json(pages / name / "page.json")
        bounds = []
        for file in (pages / name).glob("visuals/*/visual.json"):
            visual = read_json(file)
            assert visual["name"] == file.parent.name
            check_fields(visual)
            visuals.append(visual["visual"]["visualType"])
            placement = visual["position"]
            left, top = placement["x"], placement["y"]
            right, bottom = left + placement["width"], top + placement["height"]
            assert 0 <= left < right <= page["width"]
            assert 0 <= top < bottom <= page["height"]
            bounds.append((left, top, right, bottom))
        for a, b in itertools.combinations(bounds, 2):
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]

    assert visuals.count("slicer") == 3 and visuals.count("card") == 6
    assert "pivotTable" in visuals and "tableEx" in visuals
    periods = {row["period_key"] for row in snapshots["Period"]}
    zones = {row["zone_key"] for row in snapshots["Geography"]}
    assert len(zones) == row_counts["Geography"]
    assert all(row["period_key"] in periods and row["zone_key"] in zones for row in snapshots["Hotspot"])
    summary = read_json(data / "analysis_summary.json")
    kpis = {(row["period_key"], row["scope_key"]): row for row in snapshots["KPI"]}
    top = summary["priority_hotspot"]
    all_month = kpis["month", "all"]
    for key in ("completed_trips", "valid_trips", "delayed_trips"):
        assert int(all_month[key]) == summary["quality"][key]
    for key in ("median_wait_min", "p90_wait_min"):
        assert math.isclose(float(all_month[key]), summary["sensitivity"][key])
    monthly_ranks = [row for row in snapshots["Hotspot"] if row["period_key"] == "month"]
    assert len(monthly_ranks) == summary["ranking"]["baseline_hotspots"]
    first = next(row for row in monthly_ranks if row["period_rank"] == "1")
    assert int(first["zone_key"]) == top["zone_id"]
    assert int(first["valid_trips"]) == top["valid_trips"] and int(first["delayed_trips"]) == top["delayed_trips"]
    assert math.isclose(float(first["delay_share"]), top["delay_share"])
    weekly = read_aggregates(data / "priority_hotspot_weeks.csv")
    for evidence in weekly:
        slot = next(row for row in snapshots["Hotspot"]
                    if row["period_key"] == evidence["period_key"] and int(row["zone_key"]) == top["zone_id"]
                    and row["day_type"] == top["day_type"] and row["pickup_hour"] == f"{top['pickup_hour']:02d}:00")
        assert slot["valid_trips"] == evidence["valid_trips"] and slot["delayed_trips"] == evidence["delayed_trips"]
    return row_counts


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=ROOT)
    cli.add_argument("--schema-cache", type=Path, help="Verify public Microsoft schemas using this cache.")
    args = cli.parse_args()
    print("Embedded tables match SQL exports exactly:", verify_project(args.root))
    if args.schema_cache:
        print("Microsoft JSON schemas passed:",
              verify_schemas(args.root / "power_bi", args.schema_cache))


if __name__ == "__main__":
    main()
