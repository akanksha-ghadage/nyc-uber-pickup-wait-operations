"""Build the editable PBIP report and portable Power Query snapshot."""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import hashlib
import json
from pathlib import Path
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[1]
NAME = "Uber Pickup Wait Operations"
REPORT = f"{NAME}.Report"
MODEL = f"{NAME}.SemanticModel"
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric"
RS = f"{SCHEMA}/item/report/definition"
NAVY, TEAL, MUTED, PAPER, BORDER, WHITE = (
    "#18313A", "#19776C", "#4C646D", "#EFF5F2", "#D6E5DF", "#FFFFFF"
)

# CSV header, display name, model data type, optional Sort By Column.
TABLES = {
    "Geography": ("dashboard_zones.csv", [
        ("zone_key", "Zone key", "int64", None),
        ("borough", "Borough", "string", None),
        ("pickup_zone", "Pickup zone", "string", None),
    ]),
    "Period": ("dashboard_periods.csv", [
        ("period_key", "Period key", "string", None),
        ("period_label", "Period", "string", "Period order"),
        ("period_sort", "Period order", "int64", None),
    ]),
    "KPI": ("dashboard_kpis.csv", [
        ("period_key", "Period key", "string", None),
        ("scope_key", "Scope key", "string", None),
        ("completed_trips", "Completed", "int64", None),
        ("valid_trips", "Valid", "int64", None),
        ("delayed_trips", "Delayed", "int64", None),
        ("median_wait_min", "Median", "double", None),
        ("p90_wait_min", "P90", "double", None),
    ]),
    "Heat": ("dashboard_heat.csv.gz", [
        ("period_key", "Period key", "string", None),
        ("scope_key", "Scope key", "string", None),
        ("pickup_day", "Pickup day", "string", "Day order"),
        ("day_sort", "Day order", "int64", None),
        ("pickup_hour", "Pickup hour", "string", None),
        ("valid_trips", "Valid", "int64", None),
        ("delayed_trips", "Delayed", "int64", None),
    ]),
    "Hotspot": ("dashboard_hotspots.csv", [
        ("period_key", "Period key", "string", None),
        ("zone_key", "Zone key", "int64", None),
        ("day_type", "Day type", "string", None),
        ("pickup_hour", "Time slot", "string", None),
        ("valid_trips", "Valid", "int64", None),
        ("delayed_trips", "Delayed", "int64", None),
        ("delay_share", "Share", "double", None),
        ("median_wait_min", "Median", "double", None),
        ("p90_wait_min", "P90", "double", None),
        ("peer_delay_share", "Peer share", "double", None),
        ("weeks_pattern", "Recurring weeks", "int64", None),
        ("weeks_comparable", "Comparable weeks", "int64", None),
        ("period_rank", "Rank value", "int64", None),
    ]),
}
VISIBLE_COLUMNS = {
    "Geography": {"Borough", "Pickup zone"}, "Period": {"Period"},
    "Heat": {"Pickup day", "Pickup hour"}, "Hotspot": {"Day type", "Time slot"}, "KPI": set(),
}


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def guid(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"urn:uber-pickup-wait:{name}"))


def identifier(name):
    return hashlib.sha256(name.encode()).hexdigest()[:20]


def measure_def(table_name, name, expr, fmt=None, hidden=False):
    result = {"name": name, "expression": expr, "lineageTag": guid(f"{table_name}/{name}")}
    if fmt:
        result["formatString"] = fmt
    if hidden:
        result["isHidden"] = True
    return result


def scoped_value(table, column, aggregate, scoped=True):
    filters = f"'{table}'[Period key] = PeriodKey"
    if scoped:
        filters += f", '{table}'[Scope key] = ScopeKey"
    expression = f"VAR PeriodKey = [Selected period key]\n"
    if scoped:
        expression += "VAR ScopeKey = [Selected scope key]\n"
    return expression + f"RETURN CALCULATE({aggregate}('{table}'[{column}]), {filters})"


def measures_for(table):
    if table == "KPI":
        hidden = [
            ("Selected scope key",
             "VAR ZoneKey = SELECTEDVALUE('Geography'[Zone key])\n"
             "VAR BoroughName = SELECTEDVALUE('Geography'[Borough])\n"
             "RETURN SWITCH(TRUE(), ISFILTERED('Geography'[Pickup zone]), "
             "IF(ISBLANK(ZoneKey), BLANK(), \"Z:\" & FORMAT(ZoneKey, \"0\")), "
             "ISFILTERED('Geography'[Borough]), IF(ISBLANK(BoroughName), BLANK(), \"B:\" & BoroughName), \"all\")"),
            ("Selected period key", """SELECTEDVALUE('Period'[Period key], "month")"""),
            ("Selected area", """SWITCH(TRUE(), ISFILTERED('Geography'[Pickup zone]),
                SELECTEDVALUE('Geography'[Pickup zone], "Choose one pickup zone"),
                ISFILTERED('Geography'[Borough]), SELECTEDVALUE('Geography'[Borough], "Choose one borough"),
                "All reported pickup zones")"""),
            ("Heat title", '"Pickup-day × hour delay share | " & [Selected area]'),
        ]
        numbers = [
            ("Completed trips", "Completed", "SUM", "#,##0"),
            ("Valid timing records", "Valid", "SUM", "#,##0"),
            ("Delayed trips", "Delayed", "SUM", "#,##0"),
            ("Median wait", "Median", "MAX", "0.00"),
            ("90th-percentile wait", "P90", "MAX", "0.00"),
        ]
        return ([measure_def(table, name, expr, hidden=True) for name, expr in hidden] +
                [measure_def(table, name, scoped_value(table, column, agg), fmt)
                 for name, column, agg, fmt in numbers] +
                [measure_def(table, "Delay share", "DIVIDE([Delayed trips], [Valid timing records])", "0.00%"),
                 measure_def(table, "Period caption", """SELECTEDVALUE('Period'[Period], "January 2025 (all)")""")])
    if table == "Heat":
        return [
            measure_def(table, "Heat valid", scoped_value(table, "Valid", "SUM"), "#,##0", True),
            measure_def(table, "Heat delayed", scoped_value(table, "Delayed", "SUM"), "#,##0", True),
            measure_def(table, "Hour delay share",
                        "IF(ISINSCOPE('Heat'[Pickup day]) && ISINSCOPE('Heat'[Pickup hour]) && [Heat valid] >= 30, "
                        "DIVIDE([Heat delayed], [Heat valid]))", "0%"),
            measure_def(table, "Heat fill",
                        'VAR RateValue = [Hour delay share]\n'
                        'RETURN SWITCH(TRUE(), ISBLANK(RateValue), "#FFFFFF", RateValue < 0.10, "#ECF5EF", '
                        'RateValue < 0.20, "#CFE9DC", RateValue < 0.35, "#AED9CA", "#79BAA5")',
                        hidden=True),
        ]
    if table == "Hotspot":
        bindings = [
            ("Rank", "Rank value", "MAX", "0"),
            ("Valid trips", "Valid", "SUM", "#,##0"),
            ("Trips delayed", "Delayed", "SUM", "#,##0"),
            ("Borough peer share", "Peer share", "MAX", "0.00%"),
            ("Slot median", "Median", "MAX", "0.00"),
            ("Slot p90", "P90", "MAX", "0.00"),
            ("January weeks", "Recurring weeks", "MAX", "0"),
            ("Comparable January weeks", "Comparable weeks", "MAX", "0"),
        ]
        return [measure_def(table, name, scoped_value(table, column, agg, scoped=False), fmt)
                for name, column, agg, fmt in bindings] + [
            measure_def(table, "Slot delay share", "DIVIDE([Trips delayed], [Valid trips])", "0.00%"),
        ]
    return []


def model_table(table, data):
    filename, specs = TABLES[table]
    opener = gzip.open if filename.endswith(".gz") else open
    with opener(data / filename, "rt", encoding="utf-8", newline="") as stream:
        rows = [[row[key] or None for key, *_ in specs] for row in csv.DictReader(stream)]
    compact = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
    payload = base64.b64encode(compressor.compress(compact) + compressor.flush()).decode()
    chunks = [payload[i:i + 12000] for i in range(0, len(payload), 12000)]
    packed = [f'        "{chunk}"' + ("," if i < len(chunks) - 1 else "") for i, chunk in enumerate(chunks)]
    columns = []
    for _, name, kind, sort in specs:
        column = {
            "name": name, "sourceColumn": name, "dataType": kind, "summarizeBy": "none",
            "lineageTag": guid(f"{table}/column/{name}"),
        }
        if name not in VISIBLE_COLUMNS[table]:
            column["isHidden"] = True
        if sort:
            column["sortByColumn"] = sort
        columns.append(column)
    text_columns = ", ".join(f'#"{name}" = nullable text' for _, name, _, _ in specs)
    numeric_columns = ", ".join(
        f'{{"{name}", {"Int64.Type" if kind == "int64" else "type number"}}}'
        for _, name, kind, _ in specs if kind != "string"
    )
    # Enter Data-style Power Query import, with no absolute file path or external credential.
    expression = [
        "let", f"    // Embedded aggregate snapshot generated from {filename}.",
        "    Packed = Text.Combine({", *packed, '    }, ""),',
        "    Rows = Json.Document(Binary.Decompress(Binary.FromText(Packed, BinaryEncoding.Base64), Compression.Deflate)),",
        f"    TextTable = Table.FromRows(Rows, type table [{text_columns}]),",
        f'    Typed = Table.TransformColumnTypes(TextTable, {{{numeric_columns}}}, "en-US")',
        "in", "    Typed",
    ]
    return {
        "name":table, "lineageTag":guid(f"table/{table}"), "columns":columns,
        "measures":measures_for(table), "partitions":[{
            "name":table, "mode":"import", "source":{"type":"m", "expression":expression},
        }],
    }


def write_model(project, data):
    write_json(project / MODEL / "definition.pbism", {
        "$schema": f"{SCHEMA}/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version":"1.0", "settings":{},
    })
    write_json(project / MODEL / "model.bim", {
        "name":NAME, "compatibilityLevel":1600,
        "model":{
            "culture":"en-US", "sourceQueryCulture":"en-US", "defaultPowerBIDataSourceVersion":"powerBI_V3",
            "discourageImplicitMeasures":True,
            "dataAccessOptions":{"legacyRedirects":True, "returnErrorValuesAsNull":True},
            "annotations":[
                {"name":"PBI_QueryOrder", "value":json.dumps(list(TABLES))},
                {"name":"__PBI_TimeIntelligenceEnabled", "value":"0"},
            ],
            "tables":[model_table(table, data) for table in TABLES],
            "relationships":[{
                "name":guid("relationship/hotspot-zone"), "fromTable":"Hotspot", "fromColumn":"Zone key",
                "toTable":"Geography", "toColumn":"Zone key",
                "fromCardinality":"many", "toCardinality":"one", "crossFilteringBehavior":"oneDirection",
            }],
        },
    })


def field(kind, table, name, source=None):
    ref = {"Source":source} if source else {"Entity":table}
    return {kind:{"Expression":{"SourceRef":ref}, "Property":name}}


def col(table, name, label=None):
    return ("Column", table, name, label)


def measure(table, name, label=None):
    return ("Measure", table, name, label)


def literal(value):
    if isinstance(value, bool):
        value = str(value).lower()
    elif isinstance(value, str):
        value = "'" + value.replace("'", "''") + "'"
    else:
        value = f"{value}D"
    return {"expr":{"Literal":{"Value":value}}}


def color(hex_code):
    return {"solid":{"color":literal(hex_code)}}


def dynamic(table, name):
    return {"expr":field("Measure", table, name)}


def props(**kwargs):
    return [{"properties":{
        key:literal(value) if isinstance(value, (bool, str, int, float)) else value
        for key, value in kwargs.items()
    }}]


def query(roles, sort):
    state = {}
    for role, items in roles.items():
        projections = []
        for kind, table, name, label in items:
            obj = {
                "field":field(kind, table, name), "queryRef":f"{table}.{name}",
                "nativeQueryRef":label or name,
            }
            if label:
                obj["displayName"] = label
            if role in {"Rows", "Columns"} or (role == "Values" and len(items) == 1 and kind == "Column"):
                obj["active"] = True
            projections.append(obj)
        state[role] = {"projections":projections}
    result = {"queryState":state}
    if sort:
        kind, table, name, direction = sort
        result["sortDefinition"] = {"sort":[{"field":field(kind, table, name), "direction":direction}]}
    return result


class ReportPage:
    def __init__(self, definition):
        self.name = identifier("operations")
        self.path = definition / "pages" / self.name
        self.visuals = {}

    def visual(self, key, kind, bounds, roles=None, sort=None, objects=None, title=None,
               subtitle=None, panel=True):
        x, y, width, height = bounds
        name = self.visuals[key] = identifier(key)
        order = len(self.visuals) * 1000
        chrome = {
            "background":props(show=panel, color=color(WHITE), transparency=0),
            "border":props(show=panel, color=color(BORDER), radius=7),
            "title":props(show=bool(title)),
        }
        if title:
            chrome["title"] = props(show=True, text=title, fontSize=13, fontColor=color(NAVY), titleWrap=True)
        if subtitle:
            chrome["subTitle"] = props(show=True, text=subtitle, fontSize=10, fontColor=color(MUTED))
        body = {"visualType":kind, "visualContainerObjects":chrome}
        if roles:
            body["query"] = query(roles, sort)
        if objects:
            body["objects"] = objects
        if kind != "slicer":
            body["drillFilterOtherVisuals"] = False
        write_json(self.path / "visuals" / name / "visual.json", {
            "$schema":f"{RS}/visualContainer/2.7.0/schema.json", "name":name,
            "position":{"x":x,"y":y,"width":width,"height":height,"z":order,"tabOrder":order},
            "visual":body,
        })

    def words(self, key, bounds, lines):
        paragraphs = [{"textRuns":[{"value":text, "textStyle":{
            "fontFamily":"'Segoe UI', sans-serif", "fontSize":f"{size}pt",
            "color":shade, "fontWeight":weight,
        }}]} for text, size, shade, weight in lines]
        self.visual(key, "textbox", bounds, panel=False, objects={
            "general":[{"properties":{"paragraphs":paragraphs}}],
        })

    def finish(self):
        interactions = [
            {"source":self.visuals[source], "target":target, "type":"NoFilter"}
            for source in ("heat", "ranked")
            for key, target in self.visuals.items() if key != source
        ]
        write_json(self.path / "page.json", {
            "$schema":f"{RS}/page/2.0.0/schema.json", "name":self.name,
            "displayName":"Pickup operations", "displayOption":"FitToPage",
            "width":1440, "height":930, "visualInteractions":interactions,
            "objects":{"background":props(color=color(PAPER), transparency=0)},
        })


def write_report(project):
    definition = project / REPORT / "definition"
    write_json(project / f"{NAME}.pbip", {
        "$schema":f"{SCHEMA}/pbip/pbipProperties/1.0.0/schema.json", "version":"1.0",
        "artifacts":[{"report":{"path":REPORT}}], "settings":{"enableAutoRecovery":True},
    })
    write_json(project / REPORT / "definition.pbir", {
        "$schema":f"{SCHEMA}/item/report/definitionProperties/2.0.0/schema.json",
        "version":"4.0", "datasetReference":{"byPath":{"path":f"../{MODEL}"}},
    })
    write_json(definition / "version.json", {
        "$schema":f"{RS}/versionMetadata/1.0.0/schema.json", "version":"2.0.0",
    })
    write_json(definition / "report.json", {
        "$schema":f"{RS}/report/3.0.0/schema.json",
        "themeCollection":{"baseTheme":{
            "name":"CY24SU10", "type":"SharedResources",
            "reportVersionAtImport":{"visual":"1.8.95","report":"2.0.95","page":"1.3.95"},
        }},
    })
    page = ReportPage(definition)
    page.words("heading", (32, 23, 690, 86), [
        ("Uber pickup wait operations", 27, NAVY, "bold"),
        ("NYC TLC reported trips | January 2025 | Local pickup time", 13, MUTED, "normal"),
    ])
    for key, table, name, x, w in [
        ("borough","Geography","Borough",746,165),
        ("zone","Geography","Pickup zone",925,262),
        ("period","Period","Period",1201,207),
    ]:
        page.visual(key, "slicer", (x,32,w,68), {"Values":[col(table,name)]}, objects={
            "data":props(mode="Dropdown"), "header":props(show=True),
            "selection":props(singleSelect=True),
        })

    for i, (name, title, subtitle) in enumerate([
        ("Completed trips","Completed trips","Reported pickups in view"),
        ("Valid timing records","Valid timing records","Denominator for delay share"),
        ("Median wait","Median wait (min)","50th percentile"),
        ("90th-percentile wait","90th-percentile wait (min)","90% waited this long or less"),
        ("Delay share","Delay share","Waits over 10 minutes"),
        ("Delayed trips","Delayed trips","Number of waits over 10 minutes"),
    ]):
        page.visual(f"card {i}", "card", (32+232*i,113,216,105), {"Values":[measure("KPI",name)]},
                    title=title, subtitle=subtitle, objects={
                        "labels":props(color=color(TEAL), fontSize=27, labelDisplayUnits=1),
                        "categoryLabels":props(show=False),
                    })

    page.visual("heat", "pivotTable", (32, 234, 1376, 302), {
        "Rows":[col("Heat","Pickup day")], "Columns":[col("Heat","Pickup hour")],
        "Values":[measure("Heat","Hour delay share")],
    }, title=dynamic("KPI","Heat title"),
        subtitle="Darker cells have more frequent delays. Blank cells have fewer than 30 valid trips. Pickup hours use local time.",
        objects={
            "grid":props(gridVertical=True, gridVerticalColor=color(WHITE), gridHorizontal=True,
                         gridHorizontalColor=color(WHITE), rowPadding=7),
            "columnHeaders":props(backColor=color(PAPER), fontColor=color(NAVY), fontSize=9),
            "rowHeaders":props(backColor=color(PAPER), fontColor=color(NAVY), fontSize=10),
            "subTotals":props(rowSubtotals=False, columnSubtotals=False),
            "rowTotal":props(show=False), "columnTotal":props(show=False),
            "values":props(fontSize=10, fontColorPrimary=color(NAVY)) + [{
                "properties":{"backColor":{"solid":{"color":dynamic("Heat","Heat fill")}}},
                "selector":{"data":[{"dataViewWildcard":{"matchingOption":1}}],
                            "metadata":"Heat.Hour delay share"},
            }],
        })

    page.visual("ranked", "tableEx", (32,552,1376,315), {"Values":[
        measure("Hotspot","Rank"), col("Geography","Pickup zone"), col("Hotspot","Day type"),
        col("Hotspot","Time slot"), measure("Hotspot","Valid trips"),
        measure("Hotspot","Trips delayed","Delayed trips"), measure("Hotspot","Slot delay share","Delay share"),
        measure("Hotspot","Borough peer share","Borough peers"), measure("Hotspot","Slot median","Median min"),
        measure("Hotspot","Slot p90","P90 min"), measure("Hotspot","January weeks","Recurring weeks"),
        measure("Hotspot","Comparable January weeks","Comparable weeks"),
    ]}, sort=("Measure","Hotspot","Rank","Ascending"),
        title="Recurring pickup hotspots ranked by delayed trips",
        subtitle="January shortlist. Weekly views show shortlisted slots with at least 100 valid trips. Scroll for more rows.",
        objects={
            "grid":props(gridHorizontal=True, gridHorizontalColor=color(BORDER), rowPadding=4),
            "columnHeaders":props(backColor=color(TEAL), fontColor=color(WHITE), fontSize=10),
            "values":props(backColorPrimary=color(WHITE), backColorSecondary=color(PAPER), fontSize=10),
            "total":props(totals=False),
        })
    page.words("notes", (32,879,1376,38), [
        ("Project assumptions: delay >10 min. January candidates need ≥500 valid trips, ≥15% delayed, a higher share than borough peers, and recurrence in ≥3 weeks.",
         10, MUTED, "normal"),
        ("Reported trips only. Borough peers exclude the focal zone and match the pickup time band. Recurrence counts always refer to January.",
         10, MUTED, "normal"),
    ])
    page.finish()
    write_json(definition / "pages" / "pages.json", {
        "$schema":f"{RS}/pagesMetadata/1.0.0/schema.json", "pageOrder":[page.name], "activePageName":page.name,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--project-dir", type=Path, default=ROOT / "power_bi")
    args = parser.parse_args()
    write_model(args.project_dir, args.data_dir)
    write_report(args.project_dir)
    print(args.project_dir / f"{NAME}.pbip")


if __name__ == "__main__":
    main()
