# Project data dictionary

## TLC inputs

| Field | Meaning in this project |
|---|---|
| `hvfhs_license_num` | TLC high-volume provider code, filtered to Uber `HV0003`. |
| `request_datetime` | TLC passenger request timestamp. The analysis treats supplied times as New York local wall-clock times. |
| `pickup_datetime` | TLC pickup timestamp. Its range defines the January trip cohort. It also provides local pickup day, hour and Monday-start week. |
| `PULocationID` | TLC location where the trip began. Joined to the taxi zone lookup `LocationID`, then labeled from `Zone` and `Borough`. |

[NYC TLC HVFHV data dictionary](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_hvfhs.pdf) · [Taxi Zone Lookup](https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv)

## Hotspot CSV

Each row in `data/hotspots.csv` is one recurring January hotspot, keyed by `zone_id`, `day_type`, and `pickup_hour`. The hour is a half-open local interval. For example, hour 21 means 21:00 inclusive through 22:00 exclusive. Rate columns are decimal fractions. Percentiles use linear interpolation over original valid waits. See the README for the candidate thresholds.

| Columns | Definition |
|---|---|
| `hotspot_rank` | January rank by delayed-trip volume among qualifying recurring groups. Ties resolve by higher delay share, then zone, day type and hour. |
| `zone_id`, `zone_name`, `borough` | Named usable TLC zone and borough. |
| `day_type`, `pickup_hour`, `time_band` | Monday–Friday or Saturday–Sunday by pickup, start hour 0–23, and a human-readable band. |
| `completed_trips` | In-scope trip rows with a January pickup in the slot. Includes unusable request-to-pickup timings. |
| `valid_trips` | Completed rows with both timestamps present and a nonnegative wait. |
| `delayed_trips`, `delay_share` | Valid waits strictly over 10 minutes, and that count divided by valid trips. |
| `median_wait_min`, `p90_wait_min` | 50th and 90th percentiles of valid waits, in minutes. |
| `peer_valid_trips`, `peer_delayed_trips`, `peer_delay_share` | Pooled counts and delay share among other usable zones in the same borough, day type and pickup hour. |
| `weeks_pattern`, `weeks_comparable` | January weeks meeting the share criteria and January weeks meeting both size thresholds. Partial boundary weeks use January dates only. |
| `extreme_trips` | Valid waits strictly over 60 minutes. Included in baseline and removed in the alternate calculation. |
| `delay_share_without_extremes`, `peer_share_without_extremes` | Focal and peer shares after removing extreme records from both numerators and denominators. |
| `hotspot_rank_without_extremes`, `weeks_pattern_without_extremes` | Alternate January rank and count of weeks after reapplying all qualifying rules. Blank rank means the slot missed the alternate rule. |

## Evidence files and report snapshots

| File | Grain and use |
|---|---|
| `priority_hotspot_weeks.csv` | One row per week for the first January hotspot, with focal and peer counts and rates. |
| `sql_python_validation.csv` | One row per independently recalculated slot, showing DuckDB and Pandas counts and shares. |
| `unusable_zone_counts.csv` | Count by raw location ID and zone issue. |
| `wait_histogram.csv` | One-minute bins of valid waits, lower endpoint inclusive. |
| `dashboard_periods.csv` | Full January and five Monday-start pickup week options. |
| `dashboard_zones.csv` | One row per observed zone, with artificial key 0 grouping unusable locations as Unassigned. |
| `dashboard_kpis.csv` | Counts and exact quantiles for a period and geographic scope. Scope `all` pools all observed trips. `B:` labels a borough and `Z:` a zone key. |
| `dashboard_heat.csv.gz` | Valid and delayed counts for each period, scope, pickup day of week and pickup hour. |
| `dashboard_hotspots.csv` | Monthly candidate rows and the corresponding week slices with at least 100 valid trips. Rank is scoped to the period. |
| `analysis_summary.json` | Source SHA-256 fingerprints, assumptions, QA counts, sensitivity totals and first-ranked slot. |
