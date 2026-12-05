-- DuckDB. Run through src/analyze.py, which registers source paths as variables.
CREATE TEMP TABLE settings AS
SELECT 'HV0003' AS provider, TIMESTAMP '2025-01-01' AS pickup_start,
       TIMESTAMP '2025-02-01' AS pickup_end,
       600000000::BIGINT AS delay_us, 3600000000::BIGINT AS extreme_us,
       500 AS month_min, 100 AS week_min, 100 AS peer_min,
       0.15::DOUBLE AS share_floor, 3 AS min_recurring_weeks,
       30 AS heat_min;

CREATE TEMP VIEW source_provider AS
SELECT request_datetime, pickup_datetime, PULocationID AS pickup_zone_id
FROM read_parquet(getvariable('trip_path'))
WHERE hvfhs_license_num = 'HV0003';

CREATE TEMP TABLE scope_audit AS
SELECT COUNT(*) AS provider_file_rows,
       COUNT(*) FILTER (WHERE pickup_datetime IS NULL) AS missing_pickup_unassignable,
       COUNT(*) FILTER (WHERE pickup_datetime < pickup_start OR pickup_datetime >= pickup_end)
           AS pickups_outside_month
FROM source_provider CROSS JOIN settings;

CREATE TEMP TABLE zone_lookup AS
SELECT CAST(LocationID AS INTEGER) AS zone_id,
       trim(Borough) AS borough, trim(Zone) AS zone_name
FROM read_csv(getvariable('zone_path'), header = true, all_varchar = true);

-- Reject duplicated keys before joining so a lookup cannot inflate trip counts.
SELECT CASE WHEN COUNT(*) = COUNT(DISTINCT zone_id) THEN true
       ELSE error('Taxi zone lookup must have a distinct non-null key per row') END
FROM zone_lookup;

CREATE TEMP TABLE trips AS
WITH timed AS (
    SELECT
        date_trunc('week', p.pickup_datetime)::DATE AS week_start,
        isodow(p.pickup_datetime)::INTEGER AS pickup_dow,
        hour(p.pickup_datetime)::INTEGER AS pickup_hour,
        p.pickup_zone_id,
        z.zone_id AS lookup_id,
        z.borough,
        z.zone_name,
        epoch_us(p.pickup_datetime) - epoch_us(p.request_datetime) AS wait_us
    FROM source_provider p
    LEFT JOIN zone_lookup z ON p.pickup_zone_id = z.zone_id
    WHERE p.pickup_datetime >= TIMESTAMP '2025-01-01'
      AND p.pickup_datetime < TIMESTAMP '2025-02-01'
)
SELECT
    week_start, pickup_dow, pickup_hour,
    CASE WHEN pickup_dow <= 5 THEN 'Weekday' ELSE 'Weekend' END AS day_type,
    pickup_zone_id,
    CASE WHEN pickup_zone_id IS NULL THEN 'missing_id'
         WHEN lookup_id IS NULL THEN 'unmatched_id'
         WHEN borough IS NULL OR borough IN ('Unknown', 'N/A', '')
           OR zone_name IS NULL OR zone_name IN ('N/A', '', 'Outside of NYC')
           THEN 'lookup_placeholder'
         ELSE 'usable' END AS zone_status,
    CASE WHEN zone_status = 'usable' THEN lookup_id ELSE 0 END AS zone_key,
    CASE WHEN zone_status = 'usable' THEN borough ELSE 'Unassigned' END AS report_borough,
    CASE WHEN zone_status = 'usable' THEN zone_name ELSE 'Unassigned pickup zone' END AS report_zone,
    CASE WHEN wait_us IS NULL THEN 'missing_request'
         WHEN wait_us < 0 THEN 'negative_wait' ELSE 'valid' END AS timing_status,
    CASE WHEN timing_status = 'valid' THEN wait_us END AS wait_us,
    COALESCE(timed.wait_us > delay_us, false) AS delayed,
    COALESCE(timed.wait_us > extreme_us, false) AS extreme
FROM timed CROSS JOIN settings;

CREATE TEMP VIEW quality AS
SELECT COUNT(*) AS completed_trips,
       COUNT(*) FILTER (WHERE timing_status = 'missing_request') AS missing_request,
       COUNT(*) FILTER (WHERE timing_status = 'negative_wait') AS negative_wait,
       COUNT(wait_us) AS valid_trips,
       COUNT(*) FILTER (WHERE zone_status = 'missing_id') AS missing_zone,
       COUNT(*) FILTER (WHERE zone_status = 'unmatched_id') AS unmatched_zone,
       COUNT(*) FILTER (WHERE zone_status = 'lookup_placeholder') AS placeholder_zone,
       COUNT(*) FILTER (WHERE zone_status <> 'usable' AND timing_status <> 'valid')
           AS both_timing_and_zone_unusable,
       COUNT(*) FILTER (WHERE zone_status <> 'usable' AND timing_status = 'valid')
           AS valid_timing_unusable_zone,
       COUNT(*) FILTER (WHERE extreme) AS extreme_trips,
       COUNT(*) FILTER (WHERE wait_us = 0) AS zero_wait_trips,
       COUNT(*) FILTER (WHERE delayed) AS delayed_trips,
       MAX(wait_us) / 60000000.0 AS max_wait_minutes
FROM trips;

CREATE TEMP VIEW sensitivity AS
SELECT
    COUNT(wait_us) AS valid_trips,
    COUNT(*) FILTER (WHERE delayed) AS delayed_trips,
    COUNT(*) FILTER (WHERE delayed)::DOUBLE / NULLIF(COUNT(wait_us),0) AS delay_share,
    median(wait_us) / 60000000.0 AS median_wait_min,
    quantile_cont(wait_us,0.90) / 60000000.0 AS p90_wait_min,
    COUNT(wait_us) FILTER (WHERE NOT extreme) AS valid_without_extremes,
    COUNT(*) FILTER (WHERE delayed AND NOT extreme) AS delayed_without_extremes,
    COUNT(*) FILTER (WHERE delayed AND NOT extreme)::DOUBLE
        / NULLIF(COUNT(wait_us) FILTER (WHERE NOT extreme),0) AS share_without_extremes,
    median(wait_us) FILTER (WHERE NOT extreme) / 60000000.0 AS median_without_extremes,
    quantile_cont(wait_us,0.90) FILTER (WHERE NOT extreme) / 60000000.0 AS p90_without_extremes
FROM trips;

-- Full-month and Monday-start snapshots are peers in every export.
CREATE TEMP TABLE zone_slots AS
SELECT COALESCE(week_start::VARCHAR,'month') AS period_key,
       report_borough AS borough, report_zone AS zone_name, zone_key,
       day_type, pickup_hour,
       COUNT(*) AS completed_trips, COUNT(wait_us) AS valid_trips,
       COUNT(*) FILTER (WHERE delayed) AS delayed_trips,
       COUNT(*) FILTER (WHERE extreme) AS extreme_trips,
       median(wait_us) / 60000000.0 AS median_wait_min,
       quantile_cont(wait_us,0.90) / 60000000.0 AS p90_wait_min,
       median(wait_us) FILTER (WHERE NOT extreme) / 60000000.0 AS median_without_extremes,
       quantile_cont(wait_us,0.90) FILTER (WHERE NOT extreme) / 60000000.0 AS p90_without_extremes
FROM trips
WHERE zone_status = 'usable'
GROUP BY GROUPING SETS (
    (week_start, report_borough, report_zone, zone_key, day_type, pickup_hour),
    (report_borough, report_zone, zone_key, day_type, pickup_hour)
);

-- Compare with other usable zones in the same borough, period and pickup time band.
-- This leaves the focal zone out of its own baseline.
CREATE TEMP VIEW slot_comparisons AS
WITH peer_counts AS (
    SELECT *,
        sum(valid_trips) OVER same_band - valid_trips AS peer_valid_trips,
        sum(delayed_trips) OVER same_band - delayed_trips AS peer_delayed_trips,
        sum(extreme_trips) OVER same_band - extreme_trips AS peer_extreme_trips
    FROM zone_slots
    WINDOW same_band AS (PARTITION BY period_key, borough, day_type, pickup_hour)
)
SELECT *,
    delayed_trips::DOUBLE / NULLIF(valid_trips,0) AS delay_share,
    peer_delayed_trips::DOUBLE / NULLIF(peer_valid_trips,0) AS peer_delay_share,
    (delayed_trips-extreme_trips)::DOUBLE / NULLIF(valid_trips-extreme_trips,0)
        AS delay_share_without_extremes,
    (peer_delayed_trips-peer_extreme_trips)::DOUBLE / NULLIF(peer_valid_trips-peer_extreme_trips,0)
        AS peer_share_without_extremes
FROM peer_counts;

CREATE TEMP TABLE recurrence AS
SELECT zone_key, day_type, pickup_hour,
    COUNT(*) FILTER (WHERE valid_trips >= week_min AND peer_valid_trips >= peer_min) AS weeks_comparable,
    COUNT(*) FILTER (WHERE valid_trips >= week_min AND peer_valid_trips >= peer_min
        AND delay_share >= share_floor AND delay_share > peer_delay_share) AS weeks_pattern,
    COUNT(*) FILTER (WHERE valid_trips-extreme_trips >= week_min
        AND peer_valid_trips-peer_extreme_trips >= peer_min
        AND delay_share_without_extremes >= share_floor
        AND delay_share_without_extremes > peer_share_without_extremes) AS weeks_pattern_without_extremes
FROM slot_comparisons CROSS JOIN settings
WHERE period_key <> 'month'
GROUP BY zone_key, day_type, pickup_hour;

CREATE TEMP TABLE month_candidates AS
WITH scored AS (
    SELECT g.*, r.weeks_comparable, r.weeks_pattern, r.weeks_pattern_without_extremes,
        (valid_trips >= month_min AND peer_valid_trips >= peer_min
          AND delay_share >= share_floor AND delay_share > peer_delay_share
          AND r.weeks_pattern >= min_recurring_weeks) IS TRUE AS qualifies,
        (valid_trips-extreme_trips >= month_min AND peer_valid_trips-peer_extreme_trips >= peer_min
          AND delay_share_without_extremes >= share_floor
          AND delay_share_without_extremes > peer_share_without_extremes
          AND r.weeks_pattern_without_extremes >= min_recurring_weeks) IS TRUE AS qualifies_without_extremes
    FROM slot_comparisons g
    JOIN recurrence r USING (zone_key, day_type, pickup_hour)
    CROSS JOIN settings WHERE g.period_key = 'month'
), volume_rank AS (
    SELECT zone_key, day_type, pickup_hour,
           dense_rank() OVER (ORDER BY delayed_trips DESC) AS volume_rank
    FROM scored CROSS JOIN settings WHERE valid_trips >= month_min
), primary_rank AS (
    SELECT zone_key, day_type, pickup_hour,
           row_number() OVER (ORDER BY delayed_trips DESC, delay_share DESC, zone_key, day_type, pickup_hour)
               AS hotspot_rank
    FROM scored WHERE qualifies
), sensitivity_rank AS (
    SELECT zone_key, day_type, pickup_hour,
           row_number() OVER (ORDER BY delayed_trips-extreme_trips DESC,
               delay_share_without_extremes DESC, zone_key, day_type, pickup_hour)
               AS hotspot_rank_without_extremes
    FROM scored WHERE qualifies_without_extremes
)
SELECT s.*, v.volume_rank, p.hotspot_rank, a.hotspot_rank_without_extremes
FROM scored s
LEFT JOIN volume_rank v USING (zone_key, day_type, pickup_hour)
LEFT JOIN primary_rank p USING (zone_key, day_type, pickup_hour)
LEFT JOIN sensitivity_rank a USING (zone_key, day_type, pickup_hour);

CREATE TEMP VIEW report_hotspots AS
SELECT g.period_key, g.zone_key, g.day_type,
       printf('%02d:00',g.pickup_hour) AS pickup_hour,
       g.valid_trips, g.delayed_trips, g.delay_share, g.median_wait_min, g.p90_wait_min,
       g.peer_delay_share, m.weeks_pattern, m.weeks_comparable,
       row_number() OVER (PARTITION BY g.period_key
            ORDER BY g.delayed_trips DESC, g.delay_share DESC, g.zone_key, g.day_type, g.pickup_hour) AS period_rank
FROM slot_comparisons g
JOIN month_candidates m USING (zone_key, day_type, pickup_hour)
CROSS JOIN settings
WHERE m.qualifies AND (g.period_key = 'month' OR g.valid_trips >= week_min);

CREATE TEMP TABLE report_kpis AS
SELECT
    COALESCE(week_start::VARCHAR,'month') AS period_key,
    CASE WHEN GROUPING(zone_key)=0 THEN 'Z:' || zone_key
         WHEN GROUPING(report_borough)=0 THEN 'B:' || report_borough ELSE 'all' END AS scope_key,
    COUNT(*) AS completed_trips, COUNT(wait_us) AS valid_trips,
    COUNT(*) FILTER (WHERE delayed) AS delayed_trips,
    median(wait_us) / 60000000.0 AS median_wait_min,
    quantile_cont(wait_us,0.90) / 60000000.0 AS p90_wait_min
FROM trips
GROUP BY GROUPING SETS (
    (week_start, zone_key), (zone_key), (week_start, report_borough), (report_borough),
    (week_start), ()
);

CREATE TEMP TABLE report_heat AS
SELECT
    COALESCE(week_start::VARCHAR,'month') AS period_key,
    CASE WHEN GROUPING(zone_key)=0 THEN 'Z:' || zone_key
         WHEN GROUPING(report_borough)=0 THEN 'B:' || report_borough ELSE 'all' END AS scope_key,
    strftime(DATE '2024-01-01'+(pickup_dow-1), '%a') AS pickup_day,
    pickup_dow AS day_sort, printf('%02d',pickup_hour) AS pickup_hour,
    COUNT(wait_us) AS valid_trips, COUNT(*) FILTER (WHERE delayed) AS delayed_trips
FROM trips
GROUP BY pickup_dow, pickup_hour, GROUPING SETS (
    (week_start, zone_key), (zone_key), (week_start, report_borough), (report_borough),
    (week_start), ()
);
