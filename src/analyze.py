"""Analyze January 2025 TLC Uber trips with DuckDB, Pandas, and Matplotlib."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TRIP_FILE = "fhvhv_tripdata_2025-01.parquet"
ZONE_FILE = "taxi_zone_lookup.csv"
TEAL = "#19776c"
NAVY = "#18313a"
MUTED = "#4c646d"
PALE = "#f2f7f5"
ORANGE = "#b56828"


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def record(db, query):
    return json.loads(db.sql(query).df().to_json(orient="records", date_format="iso", double_precision=15))[0]


def write_csv(frame, path):
    compression = {"method": "gzip", "mtime": 0} if path.suffix == ".gz" else None
    frame.to_csv(path, index=False, float_format="%.12g", compression=compression)


def verify_groups(db, candidates, inputs, delay_us, extreme_us):
    selected = candidates.drop_duplicates("zone_key").head(3)
    results = []
    for candidate in selected.itertuples(index=False):
        # Retrieve the untransformed timestamps in the zone/hour. Pandas applies
        # its own day-of-week classification, validation and percentile logic.
        raw = db.execute("""
            SELECT request_datetime, pickup_datetime
            FROM read_parquet(?)
            WHERE hvfhs_license_num = 'HV0003' AND PULocationID = ?
              AND pickup_datetime >= TIMESTAMP '2025-01-01'
              AND pickup_datetime < TIMESTAMP '2025-02-01'
              AND hour(pickup_datetime) = ?
        """, [str(inputs / TRIP_FILE), int(candidate.zone_key), int(candidate.pickup_hour)]).df()
        pickup = pd.to_datetime(raw["pickup_datetime"])
        choose = pickup.dt.dayofweek.lt(5).eq(candidate.day_type == "Weekday")
        wait = (pickup - pd.to_datetime(raw["request_datetime"])).loc[choose].dt.total_seconds()
        valid = wait[wait.ge(0)]
        assert len(wait) == candidate.completed_trips
        assert len(valid) == candidate.valid_trips
        delayed = valid.gt(delay_us / 1e6).sum()
        assert delayed == candidate.delayed_trips
        assert valid.gt(extreme_us / 1e6).sum() == candidate.extreme_trips
        np.testing.assert_allclose(
            [delayed / len(valid), valid.median() / 60, valid.quantile(0.9) / 60],
            [candidate.delay_share, candidate.median_wait_min, candidate.p90_wait_min],
            rtol=1e-10, atol=1e-10,
        )
        results.append({
            "zone_id": int(candidate.zone_key), "zone_name": candidate.zone_name,
            "day_type": candidate.day_type, "pickup_hour": int(candidate.pickup_hour),
            "sql_completed": int(candidate.completed_trips), "python_completed": len(wait),
            "sql_valid": int(candidate.valid_trips), "python_valid": len(valid),
            "sql_delayed": int(candidate.delayed_trips), "python_delayed": int(delayed),
            "sql_delay_share": candidate.delay_share, "python_delay_share": delayed / len(valid),
        })
    if len(results) < 2:
        raise ValueError("Fewer than two distinct hotspot zones were available for validation.")
    return pd.DataFrame(results)


def wait_charts(db, destination, summary):
    histogram = db.sql("""
        SELECT floor(wait_us/60000000.0)::INTEGER AS minute_bucket, count(*) AS trips
        FROM trips WHERE wait_us IS NOT NULL GROUP BY 1 ORDER BY 1
    """).df()
    kpis = summary["sensitivity"]
    assert histogram["trips"].sum() == kpis["valid_trips"]
    write_csv(histogram, destination.parent / "data" / "wait_histogram.csv")

    plt.rcParams.update({"font.family": "DejaVu Sans", "axes.spines.top": False,
                         "axes.spines.right": False, "axes.labelcolor": NAVY,
                         "xtick.color": MUTED, "ytick.color": MUTED, "text.color": NAVY})
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 4.6), layout="constrained")
    visible = histogram[histogram["minute_bucket"].lt(30)]
    left.bar(visible["minute_bucket"], visible["trips"] / kpis["valid_trips"], width=1,
             align="edge", color=TEAL, edgecolor="white", linewidth=0.35)
    left.axvline(10, color=ORANGE, linewidth=1.6, ls="--", label="Delay threshold (10 min)")
    left.set(xlim=(0, 30), xlabel="Request-to-pickup minutes",
             ylabel="Share of all valid timing records", title="Most reported waits are under 10 minutes")
    left.yaxis.set_major_formatter(PercentFormatter(1))
    left.legend(frameon=False, fontsize=9)
    tail = histogram[histogram["minute_bucket"].ge(30)]
    right.bar(tail["minute_bucket"], tail["trips"], width=1, align="edge", color=TEAL)
    right.axvline(60, color=ORANGE, linewidth=1.6, ls="--", label="Sensitivity cutoff (>60 min)")
    right.set(xlabel="Request-to-pickup minutes", ylabel="Valid timing records (log scale)",
              title="The long tail extends to 178 minutes", yscale="log", ylim=(0.8, None))
    right.legend(frameon=False, fontsize=9)
    for ax in (left, right):
        ax.grid(axis="y", color="#dce8e4", alpha=0.8, linewidth=0.7)
        ax.set_axisbelow(True)
    fig.suptitle("Uber request-to-pickup wait distribution | NYC TLC, January 2025", weight="bold", fontsize=15)
    fig.savefig(destination / "wait_distribution.png", dpi=155, facecolor="white")
    plt.close(fig)


def operations_chart(heat, weekly, destination, top):
    matrix = (heat.loc[(heat["period_key"] == "month") & (heat["scope_key"] == f"Z:{int(top.zone_key)}")]
              .assign(share=lambda frame: (frame["delayed_trips"] / frame["valid_trips"])
                      .where(frame["valid_trips"].ge(30)))
              .pivot(index="day_sort", columns="pickup_hour", values="share")
              .reindex(index=range(1, 8), columns=[f"{i:02d}" for i in range(24)]))
    colors = LinearSegmentedColormap.from_list("wait", ["#f0f7f4", "#a0d0bd", "#2c826f", "#124637"])
    colors.set_bad("#e8edef")
    fig, (ax, trend) = plt.subplots(2, 1, figsize=(13, 7.4), layout="constrained",
                                     gridspec_kw={"height_ratios": [1.25, 1]})
    plot = ax.imshow(matrix, aspect="auto", cmap=colors, vmin=0, vmax=0.65)
    ax.set_xticks(np.arange(24), [f"{i:02d}" for i in range(24)], fontsize=9)
    ax.set_yticks(np.arange(7), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], fontsize=10)
    ax.set(xlabel="Local pickup hour", ylabel="Pickup day")
    ax.set_title(f"{top.zone_name} share of valid timings over 10 minutes", loc="left", weight="bold")
    scale = fig.colorbar(plot, ax=ax, pad=.012, shrink=.86)
    scale.ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    focal_hour = int(top.pickup_hour)
    for day in range(5) if top.day_type == "Weekday" else (5, 6):
        ax.add_patch(plt.Rectangle((focal_hour - .48, day - .48), .96, .96,
                                   fill=False, edgecolor="#f7c975", linewidth=1.8))

    x = np.arange(len(weekly))
    trend.plot(x, weekly["delay_share"], color=TEAL, lw=2.4, marker="o", label=top.zone_name)
    trend.plot(x, weekly["peer_delay_share"], color=ORANGE, lw=1.7, marker="s",
               label=f"Other {top.borough} zones (same slot)")
    for position, row in enumerate(weekly.itertuples(index=False)):
        trend.annotate(f"{row.delayed_trips:,} / {row.valid_trips:,}", (position, row.delay_share),
                       xytext=(0, 7), textcoords="offset points", ha="center", fontsize=8, color=NAVY)
    trend.set_xticks(x, weekly["period_label"], fontsize=9)
    ceiling = max(0.65, float(weekly["delay_share"].max()) + 0.10)
    trend.set(ylim=(0, ceiling), ylabel="Share over 10 minutes", xlabel="January pickup dates")
    trend.set_title(f"{top.day_type} {focal_hour:02d}:00–{(focal_hour + 1) % 24:02d}:00 by week",
                    loc="left", weight="bold")
    trend.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    trend.grid(axis="y", color="#dce8e4", linewidth=.7)
    trend.set_axisbelow(True)
    trend.legend(frameon=False, loc="upper right", fontsize=9)
    fig.suptitle("Pickup-delay hotspot | NYC TLC Uber trips, January 2025", weight="bold", fontsize=16)
    fig.savefig(destination / "hotspot_profile.png", dpi=155, facecolor="white")
    plt.close(fig)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input-dir", type=Path, default=ROOT / "raw")
    cli.add_argument("--output-dir", type=Path, default=ROOT)
    cli.add_argument("--threads", type=int, default=min(4, os.cpu_count() or 1))
    cli.add_argument("--memory-limit", default="2GB")
    args = cli.parse_args()
    inputs, destination = args.input_dir.resolve(), args.output_dir.resolve()
    data, charts = destination / "data", destination / "charts"
    data.mkdir(parents=True, exist_ok=True)
    charts.mkdir(parents=True, exist_ok=True)
    if not all((inputs / name).is_file() for name in (TRIP_FILE, ZONE_FILE)):
        cli.error("Run src/download.py or provide both original files in --input-dir.")

    db = duckdb.connect(config={
        "threads": args.threads, "memory_limit": args.memory_limit,
        "temp_directory": str(inputs / "duckdb-spill"),
    })
    db.execute("SET VARIABLE trip_path = ?", [str(inputs / TRIP_FILE)])
    db.execute("SET VARIABLE zone_path = ?", [str(inputs / ZONE_FILE)])
    print("Reading the four required Parquet columns and building DuckDB aggregates.", flush=True)
    db.execute((ROOT / "sql" / "analysis.sql").read_text(encoding="utf-8"))

    settings = record(db, "SELECT * FROM settings")
    quality = record(db, "SELECT * FROM quality")
    scope = record(db, "SELECT * FROM scope_audit")
    sensitivity = record(db, "SELECT * FROM sensitivity")
    assert scope["provider_file_rows"] == (quality["completed_trips"] +
        scope["missing_pickup_unassignable"] + scope["pickups_outside_month"])
    assert quality["completed_trips"] == quality["valid_trips"] + quality["negative_wait"] + quality["missing_request"]
    assert quality["extreme_trips"] == sensitivity["valid_trips"] - sensitivity["valid_without_extremes"]

    print("Recomputing three zone-hour groups in Pandas from raw timestamps.", flush=True)
    candidates = db.sql("SELECT * FROM month_candidates WHERE qualifies ORDER BY hotspot_rank").df()
    validation = verify_groups(db, candidates, inputs, settings["delay_us"], settings["extreme_us"])
    write_csv(validation, data / "sql_python_validation.csv")
    report = db.sql("SELECT * FROM report_hotspots ORDER BY period_key, period_rank").df()
    kpis = db.sql("SELECT * FROM report_kpis ORDER BY period_key, scope_key").df()
    heat = db.sql("SELECT * FROM report_heat ORDER BY period_key, scope_key, day_sort, pickup_hour").df()
    zones = db.sql("""
        SELECT DISTINCT zone_key, report_borough AS borough,
             report_zone || ' (' || zone_key || ')' AS pickup_zone
        FROM trips ORDER BY borough, pickup_zone
    """).df()
    assert not kpis.duplicated(["period_key", "scope_key"]).any()
    assert not heat.duplicated(["period_key", "scope_key", "day_sort", "pickup_hour"]).any()
    assert not report.duplicated(["period_key", "zone_key", "day_type", "pickup_hour"]).any()
    assert (heat["delayed_trips"] <= heat["valid_trips"]).all()
    kpi_counts = ["valid_trips", "delayed_trips"]
    heat_sums = heat.groupby(["period_key", "scope_key"])[kpi_counts].sum().sort_index()
    pd.testing.assert_frame_equal(heat_sums, kpis.set_index(["period_key", "scope_key"])[kpi_counts].sort_index(),
                                  check_dtype=False)
    pd.testing.assert_frame_equal(
        report.loc[report.period_key.eq("month"), ["zone_key", "day_type", "valid_trips", "delayed_trips"]]
              .reset_index(drop=True),
        candidates[["zone_key", "day_type", "valid_trips", "delayed_trips"]].reset_index(drop=True),
        check_dtype=False,
    )
    week_starts = sorted(kpis["period_key"].loc[kpis["period_key"].ne("month")].unique())
    start = pd.Timestamp("2025-01-01")
    end = pd.Timestamp("2025-01-31")
    periods = [{"period_key":"month", "period_label":"January 2025 (all)", "period_sort":0}]
    for week, key in enumerate(week_starts, start=1):
        monday = pd.Timestamp(key)
        begin, finish = max(monday, start), min(monday + pd.Timedelta(days=6), end)
        periods.append({"period_key":key, "period_label":f"Jan {begin.day}–{finish.day}", "period_sort":week})
    periods = pd.DataFrame(periods)

    columns = [
        "hotspot_rank", "zone_key", "zone_name", "borough", "day_type", "pickup_hour",
        "completed_trips", "valid_trips", "delayed_trips", "delay_share", "median_wait_min", "p90_wait_min",
        "peer_valid_trips", "peer_delayed_trips", "peer_delay_share", "weeks_pattern",
        "weeks_comparable", "extreme_trips", "delay_share_without_extremes", "peer_share_without_extremes",
        "hotspot_rank_without_extremes", "weeks_pattern_without_extremes",
    ]
    export = candidates[columns].copy().rename(columns={"zone_key": "zone_id"})
    export.insert(6, "time_band", export.apply(
        lambda row: f"{row.day_type} {row.pickup_hour:02d}:00–{(row.pickup_hour+1)%24:02d}:00", axis=1))
    for field in ("peer_valid_trips", "peer_delayed_trips", "hotspot_rank_without_extremes"):
        export[field] = export[field].astype("Int64")
    write_csv(export, data / "hotspots.csv")
    for frame, name in [
        (report, "dashboard_hotspots.csv"), (kpis, "dashboard_kpis.csv"),
        (heat, "dashboard_heat.csv.gz"), (zones, "dashboard_zones.csv"), (periods, "dashboard_periods.csv"),
    ]:
        write_csv(frame, data / name)

    top = candidates.iloc[0]
    weekly = db.execute("""
        SELECT period_key, valid_trips, delayed_trips, delay_share, peer_valid_trips,
               peer_delayed_trips, peer_delay_share, extreme_trips, delay_share_without_extremes,
               (valid_trips >= week_min AND peer_valid_trips >= peer_min AND delay_share >= share_floor
                AND delay_share > peer_delay_share) AS pattern_met
        FROM slot_comparisons CROSS JOIN settings
        WHERE period_key <> 'month' AND zone_key = ? AND day_type = ? AND pickup_hour = ?
        ORDER BY period_key
    """, [int(top.zone_key), top.day_type, int(top.pickup_hour)]).df().merge(periods, on="period_key")
    for field in ("peer_valid_trips", "peer_delayed_trips"):
        weekly[field] = weekly[field].astype("Int64")
    write_csv(weekly, data / "priority_hotspot_weeks.csv")
    ranking = record(db, """
        SELECT count(*) AS all_mapped_slots,
               count(*) FILTER (WHERE volume_rank IS NOT NULL) AS volume_qualified_slots,
               count(*) FILTER (WHERE qualifies) AS baseline_hotspots,
               count(*) FILTER (WHERE qualifies_without_extremes) AS sensitivity_hotspots,
               count(*) FILTER (WHERE qualifies AND NOT qualifies_without_extremes) AS hotspots_lost,
               count(*) FILTER (WHERE NOT qualifies AND qualifies_without_extremes) AS hotspots_gained,
               count(*) FILTER (WHERE qualifies AND qualifies_without_extremes
                   AND hotspot_rank <> hotspot_rank_without_extremes) AS reordered_hotspots
        FROM month_candidates
    """)
    zone_issues = db.sql("""
        SELECT pickup_zone_id, zone_status, count(*) AS trips
        FROM trips WHERE zone_status <> 'usable' GROUP BY ALL ORDER BY pickup_zone_id
    """).df()
    write_csv(zone_issues, data / "unusable_zone_counts.csv")
    plan = db.execute("EXPLAIN SELECT * FROM source_provider WHERE pickup_datetime >= TIMESTAMP '2025-01-01' "
                      "AND pickup_datetime < TIMESTAMP '2025-02-01'").fetchone()[1]
    (destination / "docs" / "parquet_query_plan.txt").parent.mkdir(parents=True, exist_ok=True)
    (destination / "docs" / "parquet_query_plan.txt").write_text(plan + "\n", encoding="utf-8")

    summary = {
        "sources": {name: {"bytes": (inputs/name).stat().st_size, "sha256": digest(inputs/name)}
                    for name in (TRIP_FILE, ZONE_FILE)},
        "all_provider_file_rows": db.sql("SELECT count(*) FROM read_parquet(getvariable('trip_path'))").fetchone()[0],
        "scope": scope, "settings": settings, "quality": quality, "sensitivity": sensitivity,
        "ranking": ranking, "priority_hotspot": json.loads(export.iloc[0].to_json(double_precision=15)),
        "validated_zone_hours": len(validation), "report_heat_rows": len(heat),
    }
    (data / "analysis_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    wait_charts(db, charts, summary)
    operations_chart(heat, weekly, charts, top)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
