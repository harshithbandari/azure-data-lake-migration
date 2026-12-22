import csv
import tempfile
import unittest
from pathlib import Path
from src.schema import TABLES, money_cents
from src.migration import (run, reconcile, fingerprint)

class MigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.temp.name)/"run"
        cls.summary=run(cls.root,500,3,462)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_complete_pipeline(self):
        self.assertTrue(self.summary["reconciled"])
        self.assertEqual(self.summary["rows"]["orders"],500)
        self.assertTrue(self.summary["benchmark"]["result_equal"])
        self.assertEqual(self.summary["curated"]["curated_fact_rows"], self.summary["rows"]["order_lines"])
        self.assertGreater(len(self.summary["curated"]["partition_rows"]),1)

    def test_source_targets_are_canonical(self):
        row={"product_id":"2","sku":" abc  ","category":" HOME ","list_price":"9.99"}
        self.assertEqual(TABLES["products"].from_raw(row),{"product_id":2,"sku":"ABC","category":"HOME","list_price_cents":999})
        for malformed in ("NaN","1.001","-3.00","N/A"):
            with self.assertRaises(ValueError): money_cents(malformed)

    def test_fingerprint_order_invariant_and_swap_sensitive(self):
        schema=TABLES["products"]
        a=schema.from_raw({"product_id":1,"sku":"a","category":"home","list_price":"2.00"})
        b={**a,"product_id":2,"sku":"B","list_price_cents":300}
        self.assertEqual(fingerprint([a,b],schema),fingerprint([b,a],schema))
        self.assertNotEqual(fingerprint([a,b],schema),fingerprint([{**a,"list_price_cents":300},{**b,"list_price_cents":200}],schema))
        with self.assertRaises(ValueError): fingerprint([a,a],schema)

    def test_no_silent_overwrite(self):
        with self.assertRaises(FileExistsError): run(self.root,1,3,462)

    def test_reconciliation_detects_tampering(self):
        clean=self.root/"clean"/"products.csv"
        original=clean.read_bytes()
        try:
            with clean.open(newline="") as f:
                rows=list(csv.DictReader(f)); fields=list(rows[0])
            rows[0]["list_price_cents"]=str(int(rows[0]["list_price_cents"])+1)
            with clean.open("w",newline="") as f:
                writer=csv.DictWriter(f,fieldnames=fields); writer.writeheader(); writer.writerows(rows)
            stats={t:{"source_rows":count,"raw_rows":count,"clean_rows":count} for t,count in self.summary["rows"].items()}
            validation=reconcile(self.root/"source.sqlite3",self.root/"warehouse.sqlite3",self.root,stats)
            self.assertFalse(validation["products"]["passed"])
            self.assertFalse(validation["products"]["comparisons"]["source_to_clean"])
            self.assertTrue(validation["products"]["comparisons"]["source_to_warehouse"])
        finally:
            clean.write_bytes(original)

if __name__=="__main__": unittest.main()
