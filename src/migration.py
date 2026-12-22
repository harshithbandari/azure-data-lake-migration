"""SQL Server-like source -> raw CSV -> clean CSV -> curated star + SQLite.
This runs without cloud credentials. SQL Server/ADF/Synapse assets are separate.
"""
import argparse
import csv
import hashlib
import json
import random
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from statistics import median
from time import perf_counter
from .schema import TABLES, REGIONS, STATUSES

SOURCE_SQL = """
CREATE TABLE customers(customer_id INTEGER PRIMARY KEY,name TEXT NOT NULL,region TEXT NOT NULL,created_date TEXT NOT NULL);
CREATE TABLE products(product_id INTEGER PRIMARY KEY,sku TEXT NOT NULL,category TEXT NOT NULL,list_price TEXT NOT NULL);
CREATE TABLE orders(order_id INTEGER PRIMARY KEY,customer_id INTEGER REFERENCES customers,order_date TEXT NOT NULL,status TEXT NOT NULL);
CREATE TABLE order_lines(order_id INTEGER REFERENCES orders,line_number INTEGER,product_id INTEGER REFERENCES products,quantity INTEGER NOT NULL,unit_price TEXT NOT NULL,PRIMARY KEY(order_id,line_number));
"""
WAREHOUSE_SQL = """
CREATE TABLE dim_customer(customer_id INTEGER PRIMARY KEY,name TEXT NOT NULL,region TEXT NOT NULL,created_date TEXT NOT NULL);
CREATE TABLE dim_product(product_id INTEGER PRIMARY KEY,sku TEXT UNIQUE NOT NULL,category TEXT NOT NULL,list_price_cents INTEGER NOT NULL CHECK(list_price_cents>=0));
CREATE TABLE dim_order(order_id INTEGER PRIMARY KEY,customer_id INTEGER NOT NULL REFERENCES dim_customer,order_date TEXT NOT NULL,status TEXT NOT NULL);
CREATE TABLE fact_order_line(
    order_id INTEGER NOT NULL REFERENCES dim_order,
    line_number INTEGER NOT NULL,
    product_id INTEGER NOT NULL REFERENCES dim_product,
    quantity INTEGER NOT NULL CHECK(quantity>0),
    unit_price_cents INTEGER NOT NULL CHECK(unit_price_cents>=0),
    PRIMARY KEY(order_id,line_number)
);
"""
TARGET = {"customers":"dim_customer", "products":"dim_product", "orders":"dim_order", "order_lines":"fact_order_line"}

def connect(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    return db

def seed_source(path, count=80000, seed=462):
    if count < 1:
        raise ValueError("order count must be positive")
    rng = random.Random(seed)
    with closing(connect(path)) as db, db:
        db.executescript(SOURCE_SQL)
        db.executemany("INSERT INTO customers VALUES(?,?,?,?)", (
            (i, f" Customer {i:05} ", rng.choice(["north "," south","EAST","west"]), (date(2018, 1, 1)+timedelta(days=rng.randrange(1200))).isoformat())
            for i in range(1, 2001)
        ))
        # Integer cents represented as DECIMAL-like text in the source.
        products = [(i, f"sku-{i:04}", rng.choice(["electronics", "home", "grocery","apparel"]), rng.randrange(100, 120000)) for i in range(1,301)]
        db.executemany("INSERT INTO products VALUES(?,?,?,?)",
                       ((i, sku, cat, decimal_str(c)) for i,sku,cat,c in products))
        orders = ((i, rng.randint(1,2000), (date(2023,1,1)+timedelta(days=rng.randrange(1096))).isoformat(),
                   rng.choices(["completed", "cancelled", "returned"], weights=[85,7,8])[0]) for i in range(1, count+1))
        db.executemany("INSERT INTO orders VALUES (?,?,?,?)", orders)
        def lines():
            for order_id in range(1,count+1):
                for j in range(1,rng.randint(1,4)+1):
                    p = rng.randrange(len(products))
                    price = max(1, products[p][3] - rng.randrange(0,min(products[p][3],500)))
                    yield (order_id, j, products[p][0], rng.randint(1,5), decimal_str(price))
        db.executemany("INSERT INTO order_lines VALUES (?,?,?,?,?)", lines())

def decimal_str(c):
    return f"{c//100}.{c%100:02}"

def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    count=0
    with path.open("w",encoding="utf-8",newline="") as out:
        w = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow(row); count+=1
    return count

def read_csv(path):
    with path.open(newline="",encoding="utf-8") as f:
        yield from csv.DictReader(f)

def db_rows(db, table):
    cursor = db.execute(f"SELECT * FROM {table}")
    fields = [c[0] for c in cursor.description]
    for row in cursor:
        yield dict(zip(fields, row))

def export_and_clean(src_path, root):
    stats={}
    with closing(connect(src_path)) as source:
        for table,schema in TABLES.items():
            raw=root/"raw"/f"{table}.csv"; clean=root/"clean"/f"{table}.csv"
            # Ledger captures source-to-file row counts without filtering records.
            stats[table]={
                "source_rows": source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                "raw_rows": write_csv(raw,schema.raw_names,db_rows(source,table))
            }
            stats[table]["clean_rows"]=write_csv(clean,schema.names,(schema.from_raw(row) for row in read_csv(raw)))
    return stats

def load_warehouse(warehouse, root):
    with closing(connect(warehouse)) as db, db:
        db.executescript(WAREHOUSE_SQL)
        for table,schema in TABLES.items():
            names=schema.names
            db.executemany(
                f"INSERT INTO {TARGET[table]} ({','.join(names)}) VALUES ({','.join('?' for _ in names)})",
                (tuple(schema.from_clean(row)[c] for c in names) for row in read_csv(root/"clean"/f"{table}.csv"))
            )
        invalid = db.execute("SELECT COUNT(*) FROM dim_order WHERE status NOT IN ('COMPLETED','CANCELLED','RETURNED')").fetchone()[0]
        invalid += db.execute("SELECT COUNT(*) FROM dim_customer WHERE region NOT IN ('NORTH','SOUTH','EAST','WEST')").fetchone()[0]
        if invalid:
            raise ValueError("Domain validation failed")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("Foreign key integrity failed")

def curate(warehouse, root):
    # Dimensions are copied to dedicated files; facts are partitioned by order month.
    with closing(connect(warehouse)) as db:
        for table in ("dim_customer","dim_product","dim_order"):
            table_path=root/"curated"/f"{table}.csv"
            fields=[r[1] for r in db.execute(f"PRAGMA table_info('{table}')")]
            write_csv(table_path,fields,db_rows(db, table))
        q = """SELECT f.order_id, f.line_number, f.product_id, o.customer_id, o.order_date,
                      o.status, c.region, p.category, f.quantity, f.unit_price_cents,
                      f.quantity*f.unit_price_cents AS line_revenue_cents
               FROM fact_order_line f JOIN dim_order o USING(order_id)
               JOIN dim_customer c USING(customer_id) JOIN dim_product p USING(product_id)
               ORDER BY o.order_date, f.order_id, f.line_number"""
        cursor=db.execute(q); fields=[d[0] for d in cursor.description]
        active_month=None; writer=None; handle=None; counts=Counter(); revenue=0
        try:
            for row in cursor:
                record=dict(zip(fields,row)); month=record["order_date"][:7]
                if month!=active_month:
                    if handle: handle.close()
                    path=root/"curated"/"fact_order_line"/f"order_month={month}"/"part-000.csv"
                    path.parent.mkdir(parents=True,exist_ok=True)
                    handle=path.open("w",encoding="utf-8",newline="")
                    writer=csv.DictWriter(handle,fieldnames=fields,lineterminator="\n")
                    writer.writeheader(); active_month=month
                writer.writerow(record)
                counts[month]+=1; revenue+=record["line_revenue_cents"]
        finally:
            if handle: handle.close()
        warehouse_total=db.execute("SELECT SUM(quantity*unit_price_cents), COUNT(*) FROM fact_order_line").fetchone()
    if (revenue,sum(counts.values())) != (warehouse_total[0],warehouse_total[1]):
        raise ValueError("Curated totals mismatch")
    # Reopen written partitions to ensure all expected rows, partitions and revenue survived serialization.
    actual=Counter(); actual_revenue=0
    for path in (root/"curated"/"fact_order_line").glob("order_month=*/part-000.csv"):
        month=path.parent.name.split("=",1)[1]
        for row in read_csv(path):
            if row["order_date"][:7] != month:
                raise ValueError("Partition/date mismatch")
            actual[month]+=1; actual_revenue+=int(row["line_revenue_cents"])
    if actual != counts or actual_revenue!=revenue:
        raise ValueError("Curated exported record totals mismatch")
    return {"partition_rows":dict(sorted(counts.items())),"curated_fact_rows":sum(counts.values()),"curated_revenue_cents":revenue}

def fingerprint(rows, schema):
    # Per-column, order-independent across input file ordering, but key-dependent.
    keys=schema.key
    ordered=sorted(rows,key=lambda r: tuple(r[k] for k in keys))
    hashes={c:hashlib.sha256() for c in schema.names}
    previous=None
    for row in ordered:
        key=tuple(row[k] for k in keys)
        if previous==key:
            raise ValueError(f"Duplicate primary key: {key}")
        previous=key
        for c,h in hashes.items():
            # Include key and field value; value swaps between rows will be detected.
            h.update(json.dumps([key,row[c]],ensure_ascii=False,separators=(",",":")).encode("utf-8")+b"\n")
    indexes=sorted(set([i for i in (0,len(ordered)//2,len(ordered)-1) if 0<=i<len(ordered)]))
    return {"rows":len(ordered),"checksums":{c:h.hexdigest() for c,h in hashes.items()},
            "samples":[ordered[i] for i in indexes]}

def reconcile(source, warehouse, root, stats):
    report={}
    with closing(connect(source)) as src, closing(connect(warehouse)) as target:
        for table,schema in TABLES.items():
            original=fingerprint((schema.from_raw(r) for r in db_rows(src,table)),schema)
            raw=fingerprint((schema.from_raw(r) for r in read_csv(root/"raw"/f"{table}.csv")),schema)
            clean=fingerprint((schema.from_clean(r) for r in read_csv(root/"clean"/f"{table}.csv")),schema)
            loaded=fingerprint(db_rows(target,TARGET[table]),schema)
            status=original==raw==clean==loaded and all(n==original["rows"] for n in stats[table].values())
            report[table]={**stats[table],"warehouse_rows":loaded["rows"],"passed":status,
                           "column_sha256":original["checksums"],
                           "sample_rows":original["samples"],
                           "comparisons":{"source_to_raw":original==raw,"source_to_clean":original==clean,"source_to_warehouse":original==loaded}}
    return report

QUERY = """
SELECT p.category, c.region, SUM(f.quantity*f.unit_price_cents) AS revenue_cents, COUNT(*) AS lines
FROM dim_order o JOIN fact_order_line f ON f.order_id=o.order_id
JOIN dim_product p ON p.product_id=f.product_id JOIN dim_customer c ON c.customer_id=o.customer_id
WHERE o.order_date >= ? AND o.order_date < ? AND o.status='COMPLETED'
GROUP BY p.category,c.region ORDER BY p.category,c.region
"""
PARAMS=("2025-06-01","2025-06-08")

def benchmark(warehouse, repeats=7):
    if repeats < 3: raise ValueError("repeats >= 3 required")
    with closing(connect(warehouse)) as db, db:
        db.execute("DROP INDEX IF EXISTS idx_orders_status_date")
        db.execute("ANALYZE")
        def measure():
            # Warm cache, repeated fully materialized result; median reduces noise.
            result=db.execute(QUERY,PARAMS).fetchall()
            plan=[list(x) for x in db.execute("EXPLAIN QUERY PLAN "+QUERY,PARAMS)]
            measurements=[]
            for _ in range(repeats):
                started=perf_counter(); rows=db.execute(QUERY,PARAMS).fetchall()
                measurements.append((perf_counter()-started)*1000)
                if rows!=result: raise AssertionError("Query output changed")
            return result,plan,measurements
        before,plan_before,old=measure()
        db.execute("CREATE INDEX idx_orders_status_date ON dim_order(status,order_date,order_id,customer_id)")
        db.execute("ANALYZE")
        after,plan_after,new=measure()
        if before!=after: raise AssertionError("Optimization changed the output")
        baseline,optimized=median(old),median(new)
        return {"platform":"SQLite local simulation; not a Synapse benchmark",
                "query":QUERY.strip(),"parameters":list(PARAMS),"repeats":repeats,
                "baseline_ms":[round(x,4) for x in old],"optimized_ms":[round(x,4) for x in new],
                "baseline_median_ms":round(baseline,4),"optimized_median_ms":round(optimized,4),
                "reduction_pct":round(100*(1-optimized/baseline),2) if baseline else None,
                "result_equal":True,"result_groups":len(before),"baseline_plan":plan_before,
                "optimized_plan":plan_after,
                "limitations":["Warm-cache local SQLite results only","One selective date/status query","Timing depends on machine, data size and load; not a cloud performance claim"]}

def run(root, count, repeats, seed):
    if root.exists():
        raise FileExistsError(f"Run path already exists: {root}. Use a new run directory.")
    root.mkdir(parents=True)
    source=root/"source.sqlite3"; warehouse=root/"warehouse.sqlite3"
    seed_source(source,count,seed)
    stats=export_and_clean(source,root)
    load_warehouse(warehouse,root)
    report=reconcile(source,warehouse,root,stats)
    (root/"reconciliation.json").write_text(json.dumps(report,indent=2)+"\n")
    if not all(t["passed"] for t in report.values()):
        raise ValueError("Reconciliation failed; refusing to curate")
    curated=curate(warehouse,root)
    (root/"curated_manifest.json").write_text(json.dumps(curated,indent=2)+"\n")
    bench=benchmark(warehouse,repeats)
    (root/"benchmark.json").write_text(json.dumps(bench,indent=2)+"\n")
    summary={"source":"synthetic SQLite stand-in for on-premises SQL Server",
             "seed":seed,"orders":count,"rows":{k:v["warehouse_rows"] for k,v in report.items()},
             "reconciled":True,"curated":curated,
             "benchmark":{"baseline_median_ms":bench["baseline_median_ms"],
                          "optimized_median_ms":bench["optimized_median_ms"],
                          "reduction_pct":bench["reduction_pct"],"result_equal":bench["result_equal"]}}
    (root/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
    return summary

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--orders",type=int,default=80000)
    parser.add_argument("--seed",type=int,default=462)
    parser.add_argument("--repeats",type=int,default=7)
    args=parser.parse_args()
    print(json.dumps(run(args.output,args.orders,args.repeats,args.seed),indent=2))

if __name__ == "__main__": main()
