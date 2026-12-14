"""
Build the Power BI dashboard as a Power BI Project (.pbip).

A .pbip is Power BI Desktop's own text-based project format: a TMDL semantic
model (tables, relationships, DAX measures, Power Query) plus a PBIR report
(pages and visuals). Open powerbi/RetailSalesSupply.pbip in Power BI Desktop,
refresh, then File > Save as to get a .pbix.

Usage
    python src/build_powerbi.py                        # data folder C:\\RetailAnalytics\\powerbi\\data\\
    python src/build_powerbi.py --data-folder "D:\\work\\Retail\\powerbi\\data\\"
"""
import argparse
import json
import shutil
import uuid
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PBI = ROOT / "powerbi"
DATA = PBI / "data"
NAME = "RetailSalesSupply"
DEFAULT_FOLDER = "C:\\RetailAnalytics\\powerbi\\data\\"

SM = PBI / f"{NAME}.SemanticModel"
RP = PBI / f"{NAME}.Report"

NS = uuid.UUID("6f1c2b1e-4a51-4f39-9a0e-2f6d3c1b7a10")


def tag(*parts) -> str:
    """Deterministic lineage tag so rebuilding gives identical files."""
    return str(uuid.uuid5(NS, "/".join(parts)))


# --------------------------------------------------------------------------- #
# Semantic model definition
# --------------------------------------------------------------------------- #
DATE_COLS = {"date_key", "sale_date", "week_end_date", "order_date", "promised_date",
             "received_date", "launch_date", "month_start"}
# numeric columns that are identifiers/attributes, never summed
NO_SUM = {"store_id", "product_id", "supplier_id", "sale_id", "po_id", "year", "quarter",
          "month", "week_of_year", "day_of_week", "is_weekend", "lead_time_days",
          "size_factor", "on_time_rate", "unit_price", "unit_cost", "discount_pct",
          "reorder_point", "current_reorder_point", "recommended_reorder_point",
          "safety_stock", "order_up_to", "days_of_cover", "fc_daily_units", "daily_std"}
MONEY_COLS = {"unit_price", "unit_cost", "revenue", "cogs", "inventory_value", "order_cost",
              "suggested_order_cost"}

# reorder_plan is a row-level list: show raw values rather than sums
TABLE_NO_SUM = {"reorder_plan"}

SORT_BY = {("dim_date", "month_name"): "month", ("dim_date", "day_name"): "day_of_week"}

FMT_MONEY = r"\$#,0;(\$#,0);\$#,0"
FMT_MONEY2 = r"\$#,0.00;(\$#,0.00);\$#,0.00"
FMT_PCT = "0.0%;-0.0%;0.0%"
FMT_INT = "#,0"
FMT_DEC = "#,0.0"

# (table, name, DAX, format, display folder)
MEASURES = [
    # Sales
    ("fact_sales", "Revenue", "SUM ( fact_sales[revenue] )", FMT_MONEY, "Sales"),
    ("fact_sales", "COGS", "SUM ( fact_sales[cogs] )", FMT_MONEY, "Sales"),
    ("fact_sales", "Gross Profit", "[Revenue] - [COGS]", FMT_MONEY, "Sales"),
    ("fact_sales", "Gross Margin %", "DIVIDE ( [Gross Profit], [Revenue] )", FMT_PCT, "Sales"),
    ("fact_sales", "Units Sold", "SUM ( fact_sales[quantity] )", FMT_INT, "Sales"),
    ("fact_sales", "Avg Selling Price", "DIVIDE ( [Revenue], [Units Sold] )", FMT_MONEY2, "Sales"),
    ("fact_sales", "Revenue PY",
     "CALCULATE ( [Revenue], SAMEPERIODLASTYEAR ( dim_date[date_key] ) )", FMT_MONEY, "Sales"),
    ("fact_sales", "Revenue YoY %",
     "VAR py = [Revenue PY] RETURN IF ( NOT ISBLANK ( py ), DIVIDE ( [Revenue] - py, py ) )",
     FMT_PCT, "Sales"),
    ("fact_sales", "Revenue YTD", "TOTALYTD ( [Revenue], dim_date[date_key] )", FMT_MONEY, "Sales"),
    ("fact_sales", "Revenue 3M Moving Avg",
     "DIVIDE ( CALCULATE ( [Revenue], DATESINPERIOD ( dim_date[date_key], MAX ( dim_date[date_key] ), -3, MONTH ) ), 3 )",
     FMT_MONEY, "Sales"),
    ("fact_sales", "Promo Revenue",
     "CALCULATE ( [Revenue], fact_sales[discount_pct] > 0 )", FMT_MONEY, "Sales"),
    ("fact_sales", "Promo Share %", "DIVIDE ( [Promo Revenue], [Revenue] )", FMT_PCT, "Sales"),
    ("fact_sales", "Revenue Share %",
     "DIVIDE ( [Revenue], CALCULATE ( [Revenue], ALLSELECTED ( dim_product ) ) )", FMT_PCT, "Sales"),
    # Inventory
    ("fact_inventory_weekly", "Avg Inventory Value",
     "AVERAGEX ( VALUES ( fact_inventory_weekly[week_end_date] ), CALCULATE ( SUM ( fact_inventory_weekly[inventory_value] ) ) )",
     FMT_MONEY, "Inventory"),
    ("fact_inventory_weekly", "Inventory Value Latest",
     "CALCULATE ( SUM ( fact_inventory_weekly[inventory_value] ), LASTDATE ( fact_inventory_weekly[week_end_date] ) )",
     FMT_MONEY, "Inventory"),
    ("fact_inventory_weekly", "Inventory Turnover",
     "DIVIDE ( [COGS], [Avg Inventory Value] ) * DIVIDE ( 365, COUNTROWS ( VALUES ( fact_sales[sale_date] ) ) )",
     "#,0.0", "Inventory"),
    ("fact_inventory_weekly", "Lost Sales Units",
     "SUM ( fact_inventory_weekly[lost_sales_units] )", FMT_INT, "Inventory"),
    ("fact_inventory_weekly", "Fill Rate %",
     "VAR sold = SUM ( fact_inventory_weekly[units_sold_week] ) RETURN DIVIDE ( sold, sold + [Lost Sales Units] )",
     FMT_PCT, "Inventory"),
    ("fact_inventory_weekly", "Est Lost Revenue",
     "SUMX ( fact_inventory_weekly, fact_inventory_weekly[lost_sales_units] * RELATED ( dim_product[unit_price] ) )",
     FMT_MONEY, "Inventory"),
    ("fact_inventory_weekly", "Stockout Days",
     "SUM ( fact_inventory_weekly[stockout_days] )", FMT_INT, "Inventory"),
    # Supply
    ("fact_purchase_orders", "PO Count", "COUNTROWS ( fact_purchase_orders )", FMT_INT, "Supply"),
    ("fact_purchase_orders", "PO Spend", "SUM ( fact_purchase_orders[order_cost] )", FMT_MONEY, "Supply"),
    ("fact_purchase_orders", "On-Time Delivery %",
     "DIVIDE ( CALCULATE ( [PO Count], FILTER ( fact_purchase_orders, NOT ISBLANK ( fact_purchase_orders[received_date] ) && fact_purchase_orders[received_date] <= fact_purchase_orders[promised_date] ) ), CALCULATE ( [PO Count], NOT ISBLANK ( fact_purchase_orders[received_date] ) ) )",
     FMT_PCT, "Supply"),
    ("fact_purchase_orders", "Avg Lead Time Days",
     "AVERAGEX ( FILTER ( fact_purchase_orders, NOT ISBLANK ( fact_purchase_orders[received_date] ) ), DATEDIFF ( fact_purchase_orders[order_date], fact_purchase_orders[received_date], DAY ) )",
     FMT_DEC, "Supply"),
    # Forecast
    ("fact_demand_forecast", "Actual Demand", "SUM ( fact_demand_forecast[actual_demand] )", FMT_INT, "Forecast"),
    ("fact_demand_forecast", "Forecast Demand", "SUM ( fact_demand_forecast[forecast] )", FMT_INT, "Forecast"),
    ("fact_demand_forecast", "Forecast Lower 80", "SUM ( fact_demand_forecast[lower_80] )", FMT_INT, "Forecast"),
    ("fact_demand_forecast", "Forecast Upper 80", "SUM ( fact_demand_forecast[upper_80] )", FMT_INT, "Forecast"),
    ("fact_demand_forecast", "Backtest Forecast", "SUM ( fact_demand_forecast[backtest_forecast] )", FMT_INT, "Forecast"),
    ("fact_demand_forecast", "Backtest WAPE %",
     "VAR t = FILTER ( fact_demand_forecast, NOT ISBLANK ( fact_demand_forecast[backtest_forecast] ) ) RETURN DIVIDE ( SUMX ( t, ABS ( fact_demand_forecast[actual_demand] - fact_demand_forecast[backtest_forecast] ) ), SUMX ( t, fact_demand_forecast[actual_demand] ) )",
     FMT_PCT, "Forecast"),
    # Replenishment
    ("reorder_plan", "SKUs To Reorder",
     "CALCULATE ( COUNTROWS ( reorder_plan ), reorder_plan[suggested_order_qty] > 0 )", FMT_INT, "Replenishment"),
    ("reorder_plan", "Suggested PO Value", "SUM ( reorder_plan[suggested_order_cost] )", FMT_MONEY, "Replenishment"),
    ("reorder_plan", "Stocked Out SKUs",
     "CALCULATE ( COUNTROWS ( reorder_plan ), reorder_plan[status] = \"Stocked out - expedite\" )",
     FMT_INT, "Replenishment"),
]

# (from table.column  [many side], to table.column [one side])
RELATIONSHIPS = [
    ("fact_sales", "sale_date", "dim_date", "date_key"),
    ("fact_sales", "product_id", "dim_product", "product_id"),
    ("fact_sales", "store_id", "dim_store", "store_id"),
    ("fact_inventory_weekly", "week_end_date", "dim_date", "date_key"),
    ("fact_inventory_weekly", "product_id", "dim_product", "product_id"),
    ("fact_inventory_weekly", "store_id", "dim_store", "store_id"),
    ("fact_purchase_orders", "order_date", "dim_date", "date_key"),
    ("fact_purchase_orders", "product_id", "dim_product", "product_id"),
    ("fact_purchase_orders", "store_id", "dim_store", "store_id"),
    # suppliers filter POs through products (a direct PO->supplier link would be an ambiguous path)
    ("dim_product", "supplier_id", "dim_supplier", "supplier_id"),
    ("reorder_plan", "product_id", "dim_product", "product_id"),
    ("reorder_plan", "store_id", "dim_store", "store_id"),
]

TABLES = ["dim_date", "dim_product", "dim_store", "dim_supplier", "fact_sales",
          "fact_inventory_weekly", "fact_purchase_orders", "fact_demand_forecast", "reorder_plan"]


def tmdl_name(n: str) -> str:
    return n if n.replace("_", "").isalnum() else "'" + n.replace("'", "''") + "'"


def column_spec(table: str, col: str, dtype: str):
    """-> (tmdl dataType, M type, formatString, summarizeBy)"""
    if col in DATE_COLS:
        return "dateTime", "type date", "Short Date", "none"
    if dtype.startswith("int"):
        summ = "none" if (col in NO_SUM or table in TABLE_NO_SUM) else "sum"
        return "int64", "Int64.Type", "0" if summ == "none" else FMT_INT, summ
    if dtype.startswith("float"):
        summ = "none" if (col in NO_SUM or table in TABLE_NO_SUM) else "sum"
        fmt = FMT_MONEY2 if col in MONEY_COLS else ("0.0%" if col == "discount_pct" else "#,0.00")
        return "double", "type number", fmt, summ
    return "string", "type text", None, "none"


def table_tmdl(table: str) -> str:
    df = pd.read_csv(DATA / f"{table}.csv", nrows=5000)
    lines = [f"table {table}", f"\tlineageTag: {tag(table)}"]
    if table == "dim_date":
        lines.append("\tdataCategory: Time")
    lines.append("")

    for t, name, dax, fmt, folder in MEASURES:
        if t != table:
            continue
        lines += [f"\tmeasure {tmdl_name(name)} = {dax}",
                  f"\t\tformatString: {fmt}",
                  f"\t\tdisplayFolder: {folder}",
                  f"\t\tlineageTag: {tag(table, 'measure', name)}", ""]

    m_types = []
    for col, dtype in df.dtypes.astype(str).items():
        dt, mtype, fmt, summ = column_spec(table, col, dtype)
        m_types.append(f'{{"{col}", {mtype}}}')
        lines.append(f"\tcolumn {tmdl_name(col)}")
        lines.append(f"\t\tdataType: {dt}")
        if table == "dim_date" and col == "date_key":
            lines.append("\t\tisKey")
        if fmt:
            lines.append(f"\t\tformatString: {fmt}")
        lines += [f"\t\tlineageTag: {tag(table, col)}",
                  f"\t\tsummarizeBy: {summ}",
                  f"\t\tsourceColumn: {col}"]
        if (table, col) in SORT_BY:
            lines.append(f"\t\tsortByColumn: {SORT_BY[(table, col)]}")
        lines += ["", "\t\tannotation SummarizationSetBy = Automatic", ""]
        if dt == "dateTime":
            lines += ["\t\tannotation UnderlyingDateTimeDataType = Date", ""]

    m = [
        "let",
        f'    Source = Csv.Document(File.Contents(DataFolder & "{table}.csv"), [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),',
        "    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),",
        '    Blanks = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, Table.ColumnNames(Headers)),',
        f'    Typed = Table.TransformColumnTypes(Blanks, {{{", ".join(m_types)}}}, "en-US")',
        "in",
        "    Typed",
    ]
    lines += [f"\tpartition {table} = m", "\t\tmode: import", "\t\tsource ="]
    lines += ["\t\t\t\t" + x for x in m]
    lines += ["", "\tannotation PBI_NavigationStepName = Navigation", "",
              "\tannotation PBI_ResultType = Table", ""]
    return "\n".join(lines)


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def wjson(path: Path, obj):
    write(path, json.dumps(obj, indent=2) + "\n")


def build_semantic_model(data_folder: str):
    d = SM / "definition"
    wjson(SM / "definition.pbism", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.2", "settings": {}})
    wjson(SM / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": tag("semanticmodel")}})
    wjson(SM / ".pbi" / "editorSettings.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/editorSettings/1.0.0/schema.json",
        "autodetectRelationships": False, "parallelQueryLoading": True,
        "typeDetectionEnabled": True, "relationshipImportEnabled": False,
        "shouldNotifyUserOfNameConflictResolution": True})

    write(d / "database.tmdl", "database\n\tcompatibilityLevel: 1606\n\n")
    order = json.dumps(["DataFolder"] + TABLES)
    model = [
        "model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tsourceQueryCulture: en-US", "\tdataAccessOptions", "\t\tlegacyRedirects",
        "\t\treturnErrorValuesAsNull", "",
        'annotation PBI_ProTooling = ["DevMode"]', "",
        f"annotation PBI_QueryOrder = {order}", "",
        "annotation __PBI_TimeIntelligenceEnabled = 0", "",
    ] + [f"ref table {t}" for t in TABLES] + ["", "ref cultureInfo en-US", ""]
    write(d / "model.tmdl", "\n".join(model))
    folder = data_folder.replace('"', '""')
    write(d / "expressions.tmdl",
          f'expression DataFolder = "{folder}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
          f"\tlineageTag: {tag('DataFolder')}\n\n"
          "\tannotation PBI_NavigationStepName = Navigation\n\n"
          "\tannotation PBI_ResultType = Text\n\n")
    rel = []
    for ft, fc, tt, tc in RELATIONSHIPS:
        rel += [f"relationship {tag('rel', ft, fc, tt)}", f"\tfromColumn: {ft}.{fc}",
                f"\ttoColumn: {tt}.{tc}", ""]
    write(d / "relationships.tmdl", "\n".join(rel))
    write(d / "cultures" / "en-US.tmdl",
          "cultureInfo en-US\n\n\tlinguisticMetadata =\n\t\t\t{\n\t\t\t  \"Version\": \"1.0.0\",\n"
          "\t\t\t  \"Language\": \"en-US\"\n\t\t\t}\n\t\tcontentType: json\n\n")
    for t in TABLES:
        write(d / "tables" / f"{t}.tmdl", table_tmdl(t))


# --------------------------------------------------------------------------- #
# Report definition (PBIR)
# --------------------------------------------------------------------------- #
VC_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.13.0/schema.json"
MEASURE_TABLE = {name: t for t, name, *_ in MEASURES}


def M(name):
    t = MEASURE_TABLE[name]
    return {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": t}}, "Property": name}},
            "queryRef": f"{t}.{name}", "nativeQueryRef": name}


def C(table, col, active=False):
    p = {"field": {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": col}},
         "queryRef": f"{table}.{col}", "nativeQueryRef": col}
    if active:
        p["active"] = True
    return p


def lit(v):
    return {"expr": {"Literal": {"Value": v}}}


class Page:
    def __init__(self, pid, title):
        self.pid, self.title, self.visuals = pid, title, []

    def add(self, vid, vtype, x, y, w, h, roles, title=None, sort=None, objects=None):
        z = len(self.visuals) * 1000
        visual = {"visualType": vtype,
                  "query": {"queryState": {r: {"projections": p} for r, p in roles.items()}}}
        if sort:
            field, direction = sort
            visual["query"]["sortDefinition"] = {
                "sort": [{"field": field["field"], "direction": direction}], "isDefaultSort": True}
        if objects:
            visual["objects"] = objects
        if title:
            visual["visualContainerObjects"] = {
                "title": [{"properties": {"show": lit("true"), "text": lit(f"'{title}'")}}]}
        visual["drillFilterOtherVisuals"] = True
        self.visuals.append({"$schema": VC_SCHEMA, "name": vid,
                             "position": {"x": x, "y": y, "z": z, "height": h, "width": w, "tabOrder": z},
                             "visual": visual})

    def slicer(self, vid, x, table, col, title, w=220):
        self.add(vid, "slicer", x, 8, w, 56, {"Values": [C(table, col)]}, title=title,
                 objects={"data": [{"properties": {"mode": lit("'Dropdown'")}}]})

    def card(self, vid, x, y, measure, title, w=242, h=96):
        self.add(vid, "card", x, y, w, h, {"Values": [M(measure)]}, title=title)

    def std_slicers(self):
        self.slicer(self.pid + "_slYear", 10, "dim_date", "year", "Year")
        self.slicer(self.pid + "_slRegion", 240, "dim_store", "region", "Region")
        self.slicer(self.pid + "_slCategory", 470, "dim_product", "category", "Category")


def build_pages():
    pages = []

    p = Page("p1Sales", "Sales Overview")
    p.std_slicers()
    for i, (m, t) in enumerate([("Revenue", "Revenue"), ("Gross Profit", "Gross profit"),
                                ("Gross Margin %", "Gross margin"), ("Units Sold", "Units sold"),
                                ("Revenue YoY %", "Revenue YoY growth")]):
        p.card(f"p1_card{i}", 10 + i * 252, 74, m, t)
    p.add("p1_trend", "lineChart", 10, 180, 820, 270,
          {"Category": [C("dim_date", "year_month", True)], "Y": [M("Revenue"), M("Revenue PY")]},
          title="Monthly revenue vs prior year", sort=(C("dim_date", "year_month"), "Ascending"))
    p.add("p1_category", "clusteredBarChart", 840, 180, 430, 270,
          {"Category": [C("dim_product", "category", True)], "Y": [M("Revenue")],
           "Tooltips": [M("Gross Margin %")]},
          title="Revenue by category", sort=(M("Revenue"), "Descending"))
    p.add("p1_matrix", "pivotTable", 10, 460, 620, 250,
          {"Rows": [C("dim_store", "region", True)], "Columns": [C("dim_product", "category")],
           "Values": [M("Revenue")]}, title="Revenue by region and category")
    p.add("p1_weekday", "clusteredColumnChart", 640, 460, 630, 250,
          {"Category": [C("dim_date", "day_name", True)], "Y": [M("Revenue")]},
          title="Revenue by day of week", sort=(C("dim_date", "day_name"), "Ascending"))
    pages.append(p)

    p = Page("p2Products", "Products & Stores")
    p.std_slicers()
    p.add("p2_products", "tableEx", 10, 74, 620, 636,
          {"Values": [C("dim_product", "product_name"), C("dim_product", "category"),
                      C("dim_product", "abc_class"), M("Revenue"), M("Units Sold"),
                      M("Gross Margin %"), M("Revenue Share %")]},
          title="Product performance", sort=(M("Revenue"), "Descending"))
    p.add("p2_stores", "clusteredBarChart", 640, 74, 630, 300,
          {"Category": [C("dim_store", "store_name", True)], "Y": [M("Revenue")],
           "Tooltips": [M("Gross Profit")]},
          title="Store revenue league table", sort=(M("Revenue"), "Descending"))
    p.add("p2_abc", "clusteredColumnChart", 640, 384, 300, 326,
          {"Category": [C("dim_product", "abc_class", True)], "Y": [M("Revenue")]},
          title="Revenue by ABC class", sort=(C("dim_product", "abc_class"), "Ascending"))
    p.add("p2_scatter", "scatterChart", 950, 384, 320, 326,
          {"Category": [C("dim_product", "product_name", True)], "X": [M("Units Sold")],
           "Y": [M("Gross Margin %")], "Size": [M("Revenue")]},
          title="Volume vs margin by product")
    pages.append(p)

    p = Page("p3Forecast", "Demand Forecast")
    p.slicer("p3_slCategory", 10, "fact_demand_forecast", "category", "Category", w=300)
    p.card("p3_card0", 10, 74, "Forecast Demand", "Forecast demand, next 6 months (units)", w=410)
    p.card("p3_card1", 430, 74, "Backtest WAPE %", "Back-test error (WAPE)", w=410)
    p.card("p3_card2", 850, 74, "Actual Demand", "Actual demand, 2023-2025 (units)", w=420)
    p.add("p3_forecast", "lineChart", 10, 180, 1260, 300,
          {"Category": [C("fact_demand_forecast", "month_start", True)],
           "Y": [M("Actual Demand"), M("Backtest Forecast"), M("Forecast Demand"),
                 M("Forecast Lower 80"), M("Forecast Upper 80")]},
          title="Monthly demand: actuals, back-test and 6-month forecast with 80% interval",
          sort=(C("fact_demand_forecast", "month_start"), "Ascending"))
    p.add("p3_table", "pivotTable", 10, 490, 1260, 220,
          {"Rows": [C("fact_demand_forecast", "year_month", True)],
           "Columns": [C("fact_demand_forecast", "category")], "Values": [M("Forecast Demand")]},
          title="Forecast demand by month and category (units)")
    pages.append(p)

    p = Page("p4Inventory", "Inventory & Supply Chain")
    p.std_slicers()
    for i, (m, t) in enumerate([("Fill Rate %", "Fill rate"), ("Est Lost Revenue", "Est. lost revenue"),
                                ("Inventory Turnover", "Inventory turnover (annual)"),
                                ("On-Time Delivery %", "Supplier on-time delivery"),
                                ("Suggested PO Value", "Suggested PO value (Jan 2026)")]):
        p.card(f"p4_card{i}", 10 + i * 252, 74, m, t)
    p.add("p4_fill", "lineChart", 10, 180, 620, 260,
          {"Category": [C("dim_date", "year_month", True)], "Y": [M("Fill Rate %")]},
          title="Fill rate by month", sort=(C("dim_date", "year_month"), "Ascending"))
    p.add("p4_supplier", "clusteredBarChart", 640, 180, 630, 260,
          {"Category": [C("dim_supplier", "supplier_name", True)], "Y": [M("On-Time Delivery %")],
           "Tooltips": [M("Avg Lead Time Days"), M("PO Spend")]},
          title="Supplier on-time delivery", sort=(M("On-Time Delivery %"), "Descending"))
    p.add("p4_reorder", "tableEx", 10, 450, 1260, 260,
          {"Values": [C("reorder_plan", "status"), C("reorder_plan", "store_name"),
                      C("reorder_plan", "sku"), C("reorder_plan", "product_name"),
                      C("reorder_plan", "on_hand_units"), C("reorder_plan", "on_order_units"),
                      C("reorder_plan", "recommended_reorder_point"),
                      C("reorder_plan", "suggested_order_qty"),
                      C("reorder_plan", "suggested_order_cost")]},
          title="Reorder plan for January 2026",
          sort=(C("reorder_plan", "suggested_order_qty"), "Descending"))
    pages.append(p)
    return pages


def build_report():
    d = RP / "definition"
    wjson(RP / "definition.pbir", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json",
        "version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    wjson(RP / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": tag("report")}})
    version_at_import = {"visual": "1.8.96", "report": "2.0.96", "page": "1.3.96"}
    wjson(d / "report.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.3.0/schema.json",
        "themeCollection": {
            "baseTheme": {"name": "CY24SU10", "reportVersionAtImport": version_at_import,
                          "type": "SharedResources"},
            "customTheme": {"name": "RetailTheme.json", "reportVersionAtImport": version_at_import,
                            "type": "RegisteredResources"}},
        "objects": {"outspacePane": [{"properties": {"expanded": lit("false")}}]},
        "resourcePackages": [
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": "CY24SU10", "path": "BaseThemes/CY24SU10.json", "type": "BaseTheme"}]},
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": "RetailTheme.json", "path": "RetailTheme.json", "type": "CustomTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True,
                     "allowChangeFilterTypes": True, "useEnhancedTooltips": True,
                     "useDefaultAggregateDisplayName": True}})
    wjson(d / "version.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
        "version": "2.0.0"})

    pages = build_pages()
    wjson(d / "pages" / "pages.json", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json",
        "pageOrder": [p.pid for p in pages], "activePageName": pages[0].pid})
    for p in pages:
        wjson(d / "pages" / p.pid / "page.json", {
            "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json",
            "name": p.pid, "displayName": p.title, "displayOption": "FitToPage",
            "height": 720, "width": 1280})
        for v in p.visuals:
            wjson(d / "pages" / p.pid / "visuals" / v["name"] / "visual.json", v)

    base_dir = RP / "StaticResources" / "SharedResources" / "BaseThemes"
    base_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(PBI / "assets" / "CY24SU10.json", base_dir / "CY24SU10.json")
    wjson(RP / "StaticResources" / "RegisteredResources" / "RetailTheme.json", {
        "name": "Retail Analytics",
        # same fixed categorical order as the Python charts
        "dataColors": ["#257DE0", "#F47230", "#00B894", "#F2A600", "#EE7FAC", "#008A17",
                       "#6A4CE2", "#EC4647", "#5A5A5A", "#9C9C9C"],
        "foreground": "#191919", "background": "#FFFFFF", "tableAccent": "#257DE0",
        "good": "#008A17", "neutral": "#F2A600", "bad": "#EC4647"})
    return pages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-folder", default=DEFAULT_FOLDER,
                    help="Absolute path of powerbi/data on the Windows machine, ending with a backslash")
    args = ap.parse_args()
    folder = args.data_folder if args.data_folder.endswith(("\\", "/")) else args.data_folder + "\\"

    for p in (SM, RP):
        if p.exists():
            shutil.rmtree(p)
    build_semantic_model(folder)
    pages = build_report()
    wjson(PBI / f"{NAME}.pbip", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}})
    n_vis = sum(len(p.visuals) for p in pages)
    print(f"Power BI project written to powerbi/{NAME}.pbip "
          f"({len(TABLES)} tables, {len(RELATIONSHIPS)} relationships, {len(MEASURES)} measures, "
          f"{len(pages)} pages, {n_vis} visuals). Data folder: {folder}")


if __name__ == "__main__":
    main()
