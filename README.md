# Uber pickup wait operations | NYC TLC

This portfolio project identifies where long waits affected enough reported Uber trips to merit investigation. It uses 15.36 million January 2025 Uber (`HV0003`) pickup records from NYC TLC, with DuckDB for projected Parquet queries, Pandas for independent checks, Matplotlib for distribution and recurrence visualizations, and Power BI for operations reporting.

## Key finding

**JFK Airport, weekdays 21:00–22:00 local time**, ranked first among 149 recurring hotspots by delayed trips. **5,675 of 15,207 valid records (37.32%)** waited over 10 minutes. Other Queens zones in the same pickup time band had **7,745 of 92,873 (8.34%)**. The JFK pattern appeared in all five comparable January week slices. It stayed first at **37.13%** after excluding waits over 60 minutes. The study identifies an investigation priority. Dispatch-stage delays, vehicle supply, scheduled rides and access constraints require operational data.

![JFK day-by-hour delay heatmap and weekly comparison against Queens peers](charts/hotspot_profile.png)

[View the wait distribution](charts/wait_distribution.png) · [Read the one-page recommendation](docs/operations_recommendation.pdf) · [Get the interactive preview](docs/dashboard_preview.html) · [Read the SQL](sql/analysis.sql) · [Inspect the hotspot CSV](data/hotspots.csv)

## What this project demonstrates

- **Parquet at scale.** Filtered Uber and projected four fields in DuckDB across 20.4 million TLC source records. Kept the 491 MB input out of Git and included a checksum-verifying downloader.
- **Operational prioritization.** Ranked 149 recurring zone-hour hotspots using affected-trip counts, delay shares, a matched borough comparison and a weekly recurrence rule.
- **Independent validation.** Recomputed three zone-hour groups in Pandas using the underlying timestamps. Confirmed that the JFK result stayed first after excluding waits over 60 minutes.

## Use the Power BI report

Open **`power_bi/Uber Pickup Wait Operations.pbip`** in Power BI Desktop on Windows. Keep the neighboring report and semantic-model folders with it. On a fresh download, select **Home → Refresh** to load the embedded data. The project uses the enhanced Power BI report format and an imported semantic model. It contains the SQL snapshots, so Dashboard refresh needs no raw Parquet file, gateway or credentials. [Power BI project format](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview) · [Power BI Desktop requirements](https://learn.microsoft.com/en-us/power-bi/fundamentals/desktop-get-the-desktop)

- Clear the filters to see the January-wide figures. Use **Borough**, **Pickup zone** and **Period** to see a borough, a named zone, or one January week slice. When changing borough with a zone selected, clear the existing zone if needed.
- The KPI cards show the completed-trip count, valid denominator, median, P90, delay share and delayed-trip count. Each percentile was computed from the individual valid waits in the exact scope and period. The report does not average percentiles.
- The heatmap shows pickup day (Mon–Sun) by local pickup hour. Its color shows delay share, with blanks below 30 valid trips. The hotspot table shows the delayed count, the valid denominator, the delay share and the matched-borough share side by side.
- The monthly table ranks January candidates by delayed trips. In a week-only view, it reranks the January candidates with at least 100 valid trips in that week. Ranks may skip after a borough or zone filter because they refer to the selected period's unfiltered shortlist. Recurrence always refers to January.
- The [offline preview](docs/dashboard_preview.html) uses the same SQL data and runs in a browser when opened locally. On the preview file page, click **Download raw file** (the download arrow), then open the downloaded HTML in your browser.

### Check the results in Power BI Desktop

Clearing all slicers should show **15,356,455 completed trips**, **15,235,488 valid timing records**, **3.80 min median**, **8.03 min P90**, **5.32% delay share**, and **810,950 delayed trips**. The top row should show **JFK Airport, Weekday, 21:00**, with 5,675 delayed trips and 37.32% delay share.

Selecting **Queens → JFK Airport (132) → Jan 6–12** should show **70,554 completed**, **70,529 valid**, and **20,441 delayed**. For that selection, the JFK weekday 21:00 row should have **3,720 valid trips, 1,604 delayed trips, and 43.12% delayed**, with the historical recurrence column still showing five weeks.

Verified locally: official source fingerprints, three independent Pandas reconciliations, all KPI-to-heatmap aggregate counts, the embedded Power BI tables, visual bindings, and Microsoft PBIR JSON schemas. The native Power BI Desktop render and slicer behavior require a Windows session.

## Method and scope

1. Filter Uber to pickups during January. Read request time, pickup time and pickup zone ID, using provider code for the filter. Audit missing pickups at the provider-file level because they cannot be assigned to a month.
2. Subtract request timestamp from pickup timestamp. Timing is valid if both timestamps are present and the interval is nonnegative. Delay means **strictly over 10 minutes**, a project assumption. The baseline retains valid waits over 60 minutes and compares the results with those intervals removed.
3. Join TLC zone IDs. For each named zone, weekday or weekend, and pickup hour, compare with other usable zones in the same borough and time band. A January hotspot requires **500 valid trips**, **100 valid trips in the peer group**, a delay share **at least 15% and above peers**, and recurrence in **at least three** comparable weeks. A comparable week needs **100 valid trips in the slot and 100 in the peer group**. Weeks start Monday and use only dates in January. A week recurs when it passes both share tests.
4. Use a SQL window function to rank the shortlist by trips delayed. Independently recompute counts, shares and percentiles with Pandas for JFK, LaGuardia and Midtown Center. The [quality summary](docs/data_quality.md) records exceptions and the long-wait sensitivity.

The time band is based on pickup time. TLC reports trips that occurred. The selected fields cannot measure cancellation, total unmet demand, or separate scheduled pickups from on-demand trips. This is a single-month descriptive analysis.

## Reproduce the project

Use Python 3.10+ and about 1 GB of free disk space for the download and potential DuckDB spill files. In the extracted project directory, create and activate a virtual environment, then run:

```bash
python -m pip install -r requirements.txt
python src/download.py
python src/analyze.py
python src/build_powerbi.py
python src/build_preview.py
python src/build_recommendation.py
python src/check_powerbi.py
```

The source download is 491 MB and is verified against the recorded SHA-256. Keep it in `raw/` or pass `--input-dir` to the download and analysis commands. Use `--memory-limit` and `--threads` on the analysis command when needed. To additionally validate the public schemas, run `python src/check_powerbi.py --schema-cache .schema-cache` with internet access the first time. The scripts rebuild the delivered January analysis and layout. Preserve a copy of edited PBIP definitions before rebuilding the layout.

## Repository contents

- **`power_bi/`** contains the PBIP entry point, PBIR visuals and TMSL model.
- **`sql/`** contains the projected Parquet query, cleanup, benchmark, recurrence and ranking logic.
- **`src/`** contains the data downloader, analysis pipeline, builders and validation check.
- **`data/`** contains the hotspot and QA CSVs, weekly evidence, source fingerprints and filtered-dashboard snapshots. It contains aggregate data only.
- **`charts/`** contains the portfolio-ready wait distribution and hotspot profile.
- **`docs/`** contains the data quality summary, dictionary, recorded DuckDB plan, offline preview, and recommendation.
- **`PORTFOLIO.md`**, **`requirements.txt`** and **`.gitignore`** contain the resume copy, reproducibility requirements and Git exclusions.

For a publication checklist, resume bullets and an interview walkthrough, see [PORTFOLIO.md](PORTFOLIO.md).

## Sources

NYC Taxi & Limousine Commission, January 2025 High Volume For-Hire Vehicle Trip Records, the corresponding source data dictionary, and the NYC Taxi Zone Lookup. TLC receives the records from reporting providers. This project uses public TLC data and exports aggregate findings. [TLC source page](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) · [January Parquet](https://d37ci6vzurychx.cloudfront.net/trip-data/fhvhv_tripdata_2025-01.parquet) · [Taxi Zone Lookup](https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv) · [HVFHV dictionary](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_hvfhs.pdf)
