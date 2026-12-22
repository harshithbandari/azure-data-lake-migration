"""Operator-run transformation step between ADF raw export and Synapse load.

Uses the identical cleaning and validation functions exercised by local tests.
This adapter requires ADLS credentials and Azure SDK and is not cloud-tested.
"""
import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
import tempfile

from src.migration import read_csv, write_csv, load_warehouse, curate, fingerprint, connect, db_rows, TARGET
from src.schema import TABLES

def file_sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def transform_raw(root):
    """Pure local portion, usable without Azure SDK."""
    report={}
    for table,schema in TABLES.items():
        path=root/"raw"/f"{table}.csv"
        raw_fp=fingerprint((schema.from_raw(r) for r in read_csv(path)),schema)
        clean_path=root/"clean"/f"{table}.csv"
        write_csv(clean_path,schema.names,(schema.from_raw(r) for r in read_csv(path)))
        clean_fp=fingerprint((schema.from_clean(r) for r in read_csv(clean_path)),schema)
        if raw_fp!=clean_fp: raise ValueError(f"Raw/clean validation failed: {table}")
        report[table]={"source_file_sha256":file_sha(path),"clean_file_sha256":file_sha(clean_path),
                       "rows":raw_fp["rows"],"column_sha256":raw_fp["checksums"],"sample_rows":raw_fp["samples"]}
    load_warehouse(root/"validation.sqlite3",root)
    with closing(connect(root/"validation.sqlite3")) as db:
        for table,schema in TABLES.items():
            loaded=fingerprint(db_rows(db,TARGET[table]),schema)
            if loaded["checksums"]!=report[table]["column_sha256"] or loaded["rows"]!=report[table]["rows"]:
                raise ValueError(f"Loaded table integrity failed: {table}")
    report["curated"]=curate(root/"validation.sqlite3",root)
    (root/"validation_manifest.json").write_text(json.dumps(report,indent=2)+"\n")
    return report

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-url",required=True,help="https://ACCOUNT.dfs.core.windows.net")
    parser.add_argument("--filesystem",required=True)
    parser.add_argument("--run-id",required=True,help="Same immutable ID as ADF copy")
    args=parser.parse_args()
    if not args.run_id.replace("-","").replace("_","").isalnum():
        raise ValueError("Run ID must be alphanumeric with optional dash/underscore")
    from azure.identity import DefaultAzureCredential
    from azure.storage.filedatalake import DataLakeServiceClient
    filesystem=DataLakeServiceClient(account_url=args.account_url,credential=DefaultAzureCredential()).get_file_system_client(args.filesystem)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"raw").mkdir()
            for table in TABLES:
                with (root/"raw"/f"{table}.csv").open("wb") as out:
                    filesystem.get_file_client(f"raw/{args.run_id}/{table}.csv").download_file().readinto(out)
            report=transform_raw(root)
            # Use overwrite=False so an existing published snapshot cannot be silently overwritten.
            def upload(path, relative):
                remote=filesystem.get_file_client(relative)
                # ADLS hierarchical namespace requires intermediate directories.
                parts=relative.split("/")[:-1]
                from azure.core.exceptions import ResourceExistsError
                for i in range(1,len(parts)+1):
                    directory=filesystem.get_directory_client("/".join(parts[:i]))
                    try: directory.create_directory()
                    except ResourceExistsError: pass
                with path.open("rb") as f: remote.upload_data(f,overwrite=False)
            for zone in ("clean","curated"):
                for file in (root/zone).rglob("*.csv"):
                    upload(file,f"{zone}/{args.run_id}/{file.relative_to(root/zone).as_posix()}")
            upload(root/"validation_manifest.json",f"curated/{args.run_id}/validation_manifest.json")
            print(json.dumps(report,indent=2))
    finally:
        filesystem.close()

if __name__=="__main__": main()
