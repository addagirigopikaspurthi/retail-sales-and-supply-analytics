"""
Generate a realistic synthetic retail dataset (2023-01-01 .. 2025-12-31).

Tables written to data/raw/:
  stores.csv, suppliers.csv, products.csv,
  sales.csv              one row per store / product / day with units sold
  inventory_weekly.csv   end-of-week stock snapshot per store / product
  purchase_orders.csv    replenishment orders with promised vs actual receipt dates

Demand is driven by category seasonality, weekday effects, holidays, promotions,
store size and a mild growth trend. Inventory is simulated with an (s, S)
reorder policy sized on *average* demand, so seasonal peaks cause stockouts and
lost sales -- the problem a demand forecast is meant to fix.
"""
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
START, END = "2023-01-01", "2025-12-31"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw"

rng = np.random.default_rng(SEED)

# --------------------------------------------------------------------------- #
# Dimensions
# --------------------------------------------------------------------------- #
STORES = pd.DataFrame(
    [
        (1, "Downtown Flagship", "North", "Chicago", "Flagship", 1.60),
        (2, "Lakeside Mall", "North", "Milwaukee", "Mall", 1.15),
        (3, "Riverside Plaza", "East", "Boston", "Mall", 1.25),
        (4, "Harbor Point", "East", "Baltimore", "Standard", 0.90),
        (5, "Sunbelt Center", "South", "Atlanta", "Mall", 1.20),
        (6, "Gulf Coast Outlet", "South", "Houston", "Outlet", 0.85),
        (7, "Pacific Heights", "West", "San Francisco", "Flagship", 1.45),
        (8, "Desert Ridge", "West", "Phoenix", "Standard", 0.80),
    ],
    columns=["store_id", "store_name", "region", "city", "store_format", "size_factor"],
)

SUPPLIERS = pd.DataFrame(
    [
        (1, "Apex Electronics Supply", 7, 0.90),
        (2, "Northwind Apparel Co.", 10, 0.80),
        (3, "HomeGoods Wholesale", 6, 0.92),
        (4, "FreshFarm Distributors", 3, 0.95),
        (5, "TrailMark Outdoor", 12, 0.75),
        (6, "PlayWorks Toys Ltd.", 9, 0.82),
    ],
    columns=["supplier_id", "supplier_name", "lead_time_days", "on_time_rate"],
)

# Monthly seasonality multiplier per category (Jan..Dec)
SEASONALITY = {
    "Electronics":    [0.85, 0.80, 0.85, 0.85, 0.90, 0.90, 0.95, 1.05, 1.00, 1.00, 1.35, 1.80],
    "Apparel":        [0.80, 0.80, 0.95, 1.05, 1.05, 0.95, 0.90, 1.10, 1.10, 1.00, 1.15, 1.45],
    "Home & Kitchen": [0.90, 0.85, 0.95, 1.00, 1.05, 1.00, 0.95, 0.95, 0.95, 1.00, 1.25, 1.50],
    "Grocery":        [1.00, 0.95, 1.00, 1.00, 1.02, 1.03, 1.05, 1.03, 0.98, 1.00, 1.05, 1.12],
    "Outdoor":        [0.45, 0.50, 0.75, 1.10, 1.45, 1.70, 1.75, 1.40, 0.95, 0.70, 0.55, 0.70],
    "Toys":           [0.70, 0.65, 0.70, 0.75, 0.80, 0.80, 0.80, 0.85, 0.90, 1.05, 1.60, 2.60],
}
CATEGORY_SUPPLIER = {
    "Electronics": 1, "Apparel": 2, "Home & Kitchen": 3,
    "Grocery": 4, "Outdoor": 5, "Toys": 6,
}
# (subcategory/product stems, price range, margin range, base daily units per store)
CATEGORY_SPEC = {
    "Electronics": (["Wireless Earbuds", "Bluetooth Speaker", "Smart Watch", "USB-C Charger",
                     "Laptop Stand", "Webcam HD", "Power Bank", "Gaming Mouse"],
                    (19, 249), (0.18, 0.32), (0.8, 2.5)),
    "Apparel": (["Denim Jeans", "Cotton T-Shirt", "Hooded Sweatshirt", "Running Shoes",
                 "Winter Jacket", "Wool Socks", "Chino Pants", "Rain Coat"],
                (12, 139), (0.40, 0.60), (1.2, 3.5)),
    "Home & Kitchen": (["Nonstick Pan", "Coffee Maker", "Bath Towel Set", "Scented Candle",
                        "Storage Bins", "Chef Knife", "Throw Blanket", "Air Fryer"],
                       (9, 159), (0.30, 0.48), (0.8, 2.8)),
    "Grocery": (["Organic Coffee Beans", "Granola Bars", "Olive Oil", "Pasta Pack",
                 "Sparkling Water 12pk", "Dark Chocolate", "Almond Butter", "Green Tea"],
                (3, 18), (0.20, 0.32), (4.0, 9.0)),
    "Outdoor": (["Camping Tent", "Hiking Backpack", "Insulated Bottle", "Folding Chair",
                 "Sunscreen SPF50", "Cooler Box", "Garden Hose", "BBQ Grill Tools"],
                (8, 229), (0.32, 0.45), (0.6, 2.4)),
    "Toys": (["Building Blocks Set", "Plush Bear", "RC Car", "Board Game",
              "Puzzle 1000pc", "Art & Craft Kit", "Action Figure", "Science Kit"],
             (10, 89), (0.38, 0.52), (0.7, 2.2)),
}


def build_products() -> pd.DataFrame:
    rows, pid = [], 1
    for cat, (names, (pmin, pmax), (mmin, mmax), (dmin, dmax)) in CATEGORY_SPEC.items():
        for name in names:
            price = float(np.floor(rng.uniform(pmin, pmax))) + 0.99  # charm pricing
            margin = float(rng.uniform(mmin, mmax))
            # cheaper items sell more: scale demand inversely with price position
            pos = (price - pmin) / (pmax - pmin)
            base = dmax - pos * (dmax - dmin) + rng.normal(0, 0.2)
            rows.append(
                dict(
                    product_id=pid,
                    sku=f"SKU-{pid:04d}",
                    product_name=name,
                    category=cat,
                    supplier_id=CATEGORY_SUPPLIER[cat],
                    unit_price=round(price, 2),
                    unit_cost=round(price * (1 - margin), 2),
                    base_daily_demand=round(max(base, 0.3), 3),
                    launch_date=START,
                )
            )
            pid += 1
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# Calendar effects
# --------------------------------------------------------------------------- #
WEEKDAY = np.array([0.85, 0.85, 0.90, 0.95, 1.10, 1.35, 1.20])  # Mon..Sun


def holiday_boost(d: pd.Timestamp) -> float:
    """Extra demand around major US retail events."""
    m, day = d.month, d.day
    # Black Friday -> Cyber Monday (4th Thursday of Nov + 4 days)
    nov1 = pd.Timestamp(d.year, 11, 1)
    thanksgiving = nov1 + pd.Timedelta(days=(3 - nov1.weekday()) % 7 + 21)
    if thanksgiving <= d <= thanksgiving + pd.Timedelta(days=4):
        return 1.9
    if m == 12 and 10 <= day <= 24:
        return 1.35
    if m == 12 and day in (26, 27):
        return 1.30  # boxing-day returns / gift cards
    if m == 7 and day == 4:
        return 1.25
    if m == 8 and day >= 15 or m == 9 and day <= 5:
        return 1.10  # back to school
    return 1.0


# --------------------------------------------------------------------------- #
# Simulation
# --------------------------------------------------------------------------- #
def simulate(products: pd.DataFrame):
    dates = pd.date_range(START, END, freq="D")
    n_days = len(dates)
    stores, prods = STORES, products
    n_s, n_p = len(stores), len(prods)
    n = n_s * n_p

    # flatten (store, product) pairs
    store_idx = np.repeat(np.arange(n_s), n_p)
    prod_idx = np.tile(np.arange(n_p), n_s)
    store_ids = stores.store_id.values[store_idx]
    prod_ids = prods.product_id.values[prod_idx]
    cats = prods.category.values[prod_idx]
    size = stores.size_factor.values[store_idx]
    base = prods.base_daily_demand.values[prod_idx]
    price = prods.unit_price.values[prod_idx]
    cost = prods.unit_cost.values[prod_idx]
    sku_noise = rng.lognormal(0, 0.15, n)  # store-level taste for an item
    mean_demand = base * size * sku_noise

    season = np.stack([np.array(SEASONALITY[c]) for c in cats])  # n x 12

    sup = SUPPLIERS.set_index("supplier_id")
    sup_id = prods.supplier_id.values[prod_idx]
    lead = sup.loc[sup_id, "lead_time_days"].values
    on_time = sup.loc[sup_id, "on_time_rate"].values

    # (s, S) policy sized on average demand -> under-stocked in peaks
    reorder_point = np.ceil(mean_demand * (lead + 3))
    order_up_to = reorder_point + np.ceil(mean_demand * 28)
    on_hand = order_up_to.copy()

    pipeline = {}  # day index -> array of units arriving
    po_rows, sales_rows, inv_rows = [], [], []
    lost_week = np.zeros(n)
    stockout_days_week = np.zeros(n)
    sold_week = np.zeros(n)
    on_order = np.zeros(n)
    po_id = 1

    # promotions: each category gets random 7-day promo windows
    promo_calendar = {}
    for c in CATEGORY_SPEC:
        starts = rng.choice(np.arange(0, n_days - 7), size=14, replace=False)
        disc = rng.choice([0.10, 0.15, 0.20, 0.25, 0.30], size=14)
        arr = np.zeros(n_days)
        for s0, dpct in zip(starts, disc):
            arr[s0:s0 + 7] = dpct
        promo_calendar[c] = arr
    promo = np.stack([promo_calendar[c] for c in cats])  # n x n_days

    for t, d in enumerate(dates):
        # receive purchase orders due today
        if t in pipeline:
            arriving = pipeline.pop(t)
            on_hand += arriving
            on_order -= arriving

        years = t / 365.0
        trend = (1 + 0.06) ** years  # ~6% YoY growth
        disc = promo[:, t]
        lift = 1 + disc * 3.0  # price elasticity
        lam = mean_demand * season[:, d.month - 1] * WEEKDAY[d.weekday()] \
            * holiday_boost(d) * trend * lift
        demand = rng.poisson(lam)
        sold = np.minimum(demand, on_hand).astype(int)
        lost = demand - sold
        on_hand -= sold

        lost_week += lost
        sold_week += sold
        stockout_days_week += (on_hand <= 0)

        nz = np.nonzero(sold)[0]
        if nz.size:
            unit_price = price[nz] * (1 - disc[nz])
            sales_rows.append(
                np.column_stack(
                    [
                        np.full(nz.size, t),
                        store_ids[nz],
                        prod_ids[nz],
                        sold[nz],
                        np.round(unit_price, 2),
                        disc[nz],
                        cost[nz],
                    ]
                )
            )

        # replenishment check at end of day
        position = on_hand + on_order
        need = np.nonzero(position <= reorder_point)[0]
        for i in need:
            qty = int(order_up_to[i] - position[i])
            if qty <= 0:
                continue
            late = rng.random() > on_time[i]
            delay = int(rng.integers(1, 6)) if late else 0
            actual_lead = int(max(1, lead[i] + rng.integers(-1, 1) + delay))  # early/on time unless delayed
            arrive = t + actual_lead
            pipeline.setdefault(arrive, np.zeros(n))[i] += qty
            on_order[i] += qty
            po_rows.append(
                (po_id, d, dates[t] + pd.Timedelta(days=int(lead[i])),
                 dates[t] + pd.Timedelta(days=actual_lead) if arrive < n_days else pd.NaT,
                 int(store_ids[i]), int(prod_ids[i]), int(sup_id[i]), qty,
                 round(qty * cost[i], 2))
            )
            po_id += 1

        # weekly snapshot (Sunday) or last day
        if d.weekday() == 6 or t == n_days - 1:
            inv_rows.append(
                pd.DataFrame(
                    dict(
                        week_end_date=d,
                        store_id=store_ids,
                        product_id=prod_ids,
                        on_hand_units=on_hand.astype(int),
                        on_order_units=on_order.astype(int),
                        units_sold_week=sold_week.astype(int),
                        lost_sales_units=lost_week.astype(int),
                        stockout_days=stockout_days_week.astype(int),
                        reorder_point=reorder_point.astype(int),
                        inventory_value=np.round(on_hand * cost, 2),
                    )
                )
            )
            lost_week[:] = 0
            sold_week[:] = 0
            stockout_days_week[:] = 0

    sales = pd.DataFrame(
        np.vstack(sales_rows),
        columns=["day_idx", "store_id", "product_id", "quantity",
                 "unit_price", "discount_pct", "unit_cost"],
    )
    sales["sale_date"] = dates[sales.day_idx.astype(int)].date
    for c in ["store_id", "product_id", "quantity"]:
        sales[c] = sales[c].astype(int)
    sales["revenue"] = (sales.quantity * sales.unit_price).round(2)
    sales["cogs"] = (sales.quantity * sales.unit_cost).round(2)
    sales.insert(0, "sale_id", np.arange(1, len(sales) + 1))
    sales = sales[["sale_id", "sale_date", "store_id", "product_id", "quantity",
                   "unit_price", "discount_pct", "revenue", "cogs"]]

    inventory = pd.concat(inv_rows, ignore_index=True)
    inventory["week_end_date"] = inventory.week_end_date.dt.date

    pos = pd.DataFrame(
        po_rows,
        columns=["po_id", "order_date", "promised_date", "received_date",
                 "store_id", "product_id", "supplier_id", "order_qty", "order_cost"],
    )
    for c in ["order_date", "promised_date", "received_date"]:
        pos[c] = pd.to_datetime(pos[c]).dt.date
    return sales, inventory, pos


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    products = build_products()
    sales, inventory, pos = simulate(products)

    STORES.to_csv(OUT / "stores.csv", index=False)
    SUPPLIERS.to_csv(OUT / "suppliers.csv", index=False)
    products.drop(columns=["base_daily_demand"]).to_csv(OUT / "products.csv", index=False)
    sales.to_csv(OUT / "sales.csv", index=False)
    inventory.to_csv(OUT / "inventory_weekly.csv", index=False)
    pos.to_csv(OUT / "purchase_orders.csv", index=False)

    print(f"stores={len(STORES)} products={len(products)} suppliers={len(SUPPLIERS)}")
    print(f"sales rows={len(sales):,}  revenue=${sales.revenue.sum():,.0f}")
    print(f"inventory snapshots={len(inventory):,}  purchase orders={len(pos):,}")


if __name__ == "__main__":
    main()
