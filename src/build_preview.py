"""Make the offline HTML viewer from the same CSV snapshots as the Power BI model."""
import csv
import gzip
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
data = root / "data"


def load(file, conversions):
    opener = gzip.open if file.endswith(".gz") else open
    with opener(data / file, "rt", encoding="utf-8", newline="") as stream:
        return [[convert(value) if value else None for convert, value in zip(conversions, row)]
                for row in list(csv.reader(stream))[1:]]


snapshot = {
    "zones": load("dashboard_zones.csv", [int, str, str]),
    "periods": load("dashboard_periods.csv", [str, str]),
    "kpi": load("dashboard_kpis.csv", [str, str, int, int, int, float, float]),
    "hotspots": load("dashboard_hotspots.csv",
                     [str, int, str, str, int, int, float, float, float, float, int, int, int]),
}
with gzip.open(data / "dashboard_heat.csv.gz", "rt", encoding="utf-8", newline="") as stream:
    snapshot["heat"] = [[period, scope, int(day), int(hour), int(valid), int(delayed)]
                        for period, scope, _, day, hour, valid, delayed in list(csv.reader(stream))[1:]]

encoded = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
template = (Path(__file__).parent / "dashboard_template.html").read_text(encoding="utf-8")
(root / "docs" / "dashboard_preview.html").write_text(template.replace("__SNAPSHOT__", encoded), encoding="utf-8")
