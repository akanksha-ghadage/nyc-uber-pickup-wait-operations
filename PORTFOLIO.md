# Resume and GitHub handoff

## Resume entry

**Uber Pickup Wait Operations | DuckDB, Python, SQL, Power BI**

- Analyzed 15.36 million NYC TLC Uber trip records with projected DuckDB Parquet queries and built a Power BI operations report with a day-by-hour heatmap, geographic filters and rankings by delayed-trip volume.
- Identified JFK weekday pickups from 9 to 10 p.m. as the top recurring hotspot, with 5,675 delays among 15,207 valid trips (37.32%) versus 8.34% in other Queens zones. Verified the pattern across five January weeks and reconciled three zone-hour groups in Pandas.

If you have room for one bullet:

- Built a DuckDB, Pandas and Power BI pickup-delay project on 15.36 million NYC TLC Uber trips, identifying 5,675 delayed trips in JFK’s top recurring weekday slot and validating the result against borough peers and long-wait sensitivity.

A delay is a recorded request-to-pickup interval over the project’s 10-minute threshold. This is a public-data portfolio project. The report identifies where to investigate, so avoid claiming it reduced wait times or established the cause.

## Files to publish

Use **`nyc-uber-pickup-wait-operations`** as a repository name. Copy everything inside the extracted **`uber-pickup-wait`** directory to the repository root, including the hidden `.gitignore`.

- Publish **`README.md`** with the project result and the chart embedded from **`charts/`**.
- Publish all of **`power_bi/`** together so someone can open the editable report on Windows.
- Publish **`src/`**, **`sql/`**, **`requirements.txt`** and **`.gitignore`** so the analysis is reproducible.
- Publish **`data/`** for the hotspot CSV, scope snapshots, raw-source checksums and reconciliations.
- Publish **`docs/`** for the quality summary, data dictionary, browser preview and decision memo.
- Keep the 491 MB TLC Parquet download in the ignored **`raw/`** directory. The download script provides it directly from TLC. Keep local Power BI caches and generated PBIX copies out of the repository.

After creating an empty GitHub repository, run these commands from the extracted project folder. Replace the username with yours.

```bash
git init
git add .
git commit -m "Add NYC TLC Uber pickup wait analysis"
git branch -M main
git remote add origin https://github.com/YOUR_GITHUB_USERNAME/nyc-uber-pickup-wait-operations.git
git push -u origin main
```

Use the repository URL next to the project title on your resume. Before sharing it, open the GitHub README and check that the figure and file links open. [GitHub instructions for publishing local code](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)

## Two-minute interview walkthrough

1. Begin with the question. Which locations and pickup hours have both frequent delays and enough affected trips to act on?
2. Explain your scope. DuckDB reads only requested timestamps and locations plus the provider filter, and Pandas independently checks original trip rows for three hotspots.
3. Show JFK's heatmap. Use the ranked table to explain why the 21:00 slot won on trips affected even though some other slots have a higher delay share.
4. Show the matched Queens comparison, recurrence across all five month slices and the result after removing waits over 60 minutes.
5. Close with the next diagnostic step. Ask for dispatch events, driver availability, pickup-point identifiers and scheduled-booking fields to locate the stage that contributes the longest delays.
