"""Exercise cloud adapter's pure local transform without Azure credentials."""
import tempfile
from pathlib import Path
from unittest import TestCase
from src.migration import seed_source,export_and_clean
from scripts.cloud_transform import transform_raw

class TestCloudTransform(TestCase):
    def test_raw_to_clean_curated_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            seed_source(root/"source.sqlite3",35,123)
            export_and_clean(root/"source.sqlite3",root)
            for clean in (root/"clean").glob("*.csv"):
                clean.unlink()
            manifest=transform_raw(root)
            self.assertEqual(manifest["orders"]["rows"],35)
            self.assertTrue((root/"validation_manifest.json").is_file())
            self.assertEqual(manifest["curated"]["curated_fact_rows"],manifest["order_lines"]["rows"])
