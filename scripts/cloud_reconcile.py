"""Compare an actual SQL Server source and Synapse snapshot using canonical SHA256.

Use only for small demo snapshots (all rows loaded for deterministic comparison).
Take source snapshot or freeze writes during extract and comparison.
Connection strings via environment variables; never commit passwords.
"""
import os
import json
from pathlib import Path
from argparse import ArgumentParser
from contextlib import closing
from src.schema import TABLES
from src.migration import fingerprint,TARGET

def rows(connection,table,columns):
    # Table/column names derived ONLY from checked-in schema constants.
    cursor = connection.cursor()
    cursor.execute(f"SELECT {','.join('['+c+']' for c in columns)} FROM dbo.[{table}]")
    try:
        for row in cursor:
            # SQL Server DATE to canonical string, DECIMAL preserved via Decimal conversion.
            yield dict(zip(columns,row))
    finally:
        cursor.close()

def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    import pyodbc
    with closing(pyodbc.connect(os.environ["SQLSERVER_ODBC_CONNECTION"])) as source, closing(pyodbc.connect(os.environ["SYNAPSE_ODBC_CONNECTION"])) as dest:
        report={}
        for table,schema in TABLES.items():
            original=fingerprint((schema.from_raw(r) for r in rows(source,table,schema.raw_names)),schema)
            target=fingerprint((schema.from_clean(r) for r in rows(dest,TARGET[table],schema.names)),schema)
            report[table]={"passed":original==target,"source":original,"synapse":target}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    if not all(x["passed"] for x in report.values()):
        raise SystemExit("Reconciliation failed; do not promote this snapshot")
    print(f"Reconciliation passed for {len(report)} tables")

if __name__=="__main__": main()
