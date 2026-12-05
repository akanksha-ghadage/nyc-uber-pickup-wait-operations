# Data quality and sensitivity

## Scope and row flow

Source is the January 2025 NYC TLC High Volume For-Hire Vehicle Parquet file. DuckDB read `request_datetime`, `pickup_datetime`, and `PULocationID`, using `hvfhs_license_num` for the provider filter. Pickup timestamps are treated as source-local New York wall-clock values. A pickup belongs to January when it is at or after January 1 and before February 1. Reported-trip rows in this pickup cohort are the working definition of completed trips. The four-column extract does not independently verify trip completion through a drop-off timestamp. [TLC trip record data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) · [Field definitions](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_hvfhs.pdf)

- **20,405,666** public rows from all providers.
- **15,356,455** Uber rows (`HV0003`). Of these, **0** had a missing pickup timestamp and **0** had a pickup timestamp outside January. Rows with a missing pickup timestamp would be counted in the file audit and left out of pickup-based KPIs because no period can be assigned.
- **15,356,455 reported completed trips** in scope. **120,967** (0.79%) had pickup earlier than request, and **0** lacked a request timestamp. Both cases are unusable for timing analysis. **15,235,488** timing records remained (99.21% of reported completed trips). The **169** waits of exactly zero were retained.
- **528** rows lacked a usable named location. All 528 joined to TLC ID **265**, which is labeled `Outside of NYC` with borough `N/A`. There were **0** missing pickup IDs and **0** IDs with no lookup match. The lookup passed the unique-key check. Of these 528 rows, **516** had valid timing and **12** also had invalid timing. They contribute to eligible overall timing metrics when valid and appear under **Unassigned** in the report. They cannot be named-zone hotspots or borough peers.
- Timing and geography flags can overlap. **121,483** distinct in-scope records had unusable timing, unusable geography, or both (120,967 + 528 − 12).

## Baseline and long-wait sensitivity

The project defines a delay as **strictly more than 10 minutes**. A wait of exactly 10 minutes belongs in the valid denominator and is on the non-delayed side of the cutoff. A separate **strictly over 60 minutes** rule flags suspiciously long waits for a sensitivity run. These are project assumptions. The baseline retains every nonnegative wait.

| Measure | Baseline | Excluding waits over 60 minutes |
|---|---:|---:|
| Reported completed trips in scope | 15,356,455 | 15,356,455 |
| Valid timings in calculation | 15,235,488 | 15,234,806 |
| Delayed trips | 810,950 | 810,268 |
| Delay share | 5.32277% | 5.31853% |
| Median wait, minutes | 3.80 | 3.80 |
| 90th-percentile wait, minutes | 8.03 | 8.03 |
| January slots meeting hotspot criteria | 149 | 149 |
| JFK weekdays 21:00–22:00 valid timings | 15,207 | 15,162 |
| JFK weekdays 21:00–22:00 delayed trips | 5,675 | 5,630 |
| JFK weekdays 21:00–22:00 delay share | 37.32% | 37.13% |
| JFK weekdays 21:00–22:00 recurrence | 5 / 5 | 5 / 5 |
| JFK weekdays 21:00–22:00 shortlist rank | 1 | 1 |

There were **682** waits over 60 minutes in the baseline. The longest valid interval was **178.35 minutes**. Removing the flagged intervals lowered the overall delay share by **0.00424 percentage points**. The shortlist contained the same 149 slots and **nine** positions changed. The JFK slot contained **45** flagged intervals, and its matched Queens benchmark remained about **8.33%** after removal.

Some long request-to-pickup intervals could include advance bookings or timestamp anomalies. The selected fields carry no on-demand-versus-scheduled indicator or scheduled target pickup time. This extract cannot classify the tail by cause. It also does not observe cancelled requests, unserved demand, or the number of people waiting.

## Independent reconciliation

Pandas recomputed timing validity, counts, threshold shares and percentiles from original request and pickup timestamps. The reported DuckDB and Python values matched for all three tested groups.

| January weekday 21:00–22:00 | Completed trips | Valid timing records | Delayed trips | Delay share |
|---|---:|---:|---:|---:|
| JFK Airport, Queens | 15,209 | 15,207 | 5,675 | 37.32% |
| LaGuardia Airport, Queens | 14,804 | 14,775 | 4,428 | 29.97% |
| Midtown Center, Manhattan | 14,384 | 14,362 | 2,884 | 20.08% |

The aggregate heatmap valid and delayed counts also reconcile to every borough, zone, and period KPI snapshot. Source fingerprints and exact counts are in [analysis_summary.json](../data/analysis_summary.json), the group reconciliation is in [sql_python_validation.csv](../data/sql_python_validation.csv), and the recorded DuckDB scan is in [parquet_query_plan.txt](parquet_query_plan.txt).
