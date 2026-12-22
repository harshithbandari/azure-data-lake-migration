"""Canonical table definitions for the portable migration and reconciliation."""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Callable

def _exact_int(x):
    # Reject non-integer numeric objects, booleans, and fractional strings.
    if isinstance(x, bool):
        raise ValueError("Boolean is not an integer field")
    n = int(x)
    if not isinstance(x, str) and x != n:
        raise ValueError(f"Non-integral value {x!r}")
    return n

def integer(x):
    n = _exact_int(x)
    if n <= 0:
        raise ValueError(f"Expected positive integer, got {x!r}")
    return n

def money_cents(x):
    try:
        d = Decimal(str(x).strip())
        if not d.is_finite() or d < 0 or d != d.quantize(Decimal("0.01")):
            raise ValueError(f"Invalid monetary value {x!r}")
        return int(d * 100)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid monetary value {x!r}") from exc

def cents(x):
    n = _exact_int(x)
    if n < 0:
        raise ValueError("Negative value")
    return n

def nonempty(x):
    if x is None or not str(x).strip():
        raise ValueError("Missing required text")
    return str(x).strip()

def upper(x): return nonempty(x).upper()

def ymd(x):
    # Strict date conversion: input is ISO date or ISO datetime.
    s = nonempty(x)
    return (datetime.fromisoformat(s).date() if "T" in s or " " in s else date.fromisoformat(s)).isoformat()

@dataclass(frozen=True)
class Column:
    raw: str
    clean: str
    convert: Callable
    parse: Callable

@dataclass(frozen=True)
class Table:
    columns: tuple[Column, ...]
    key: tuple[str, ...]

    @property
    def raw_names(self):
        return [c.raw for c in self.columns]

    @property
    def names(self):
        return [c.clean for c in self.columns]

    def from_raw(self, row):
        return {c.clean: c.convert(row[c.raw]) for c in self.columns}

    def from_clean(self, row):
        return {c.clean: c.parse(row[c.clean]) for c in self.columns}

def same(name, convert):
    return Column(name, name, convert, convert)

TABLES = {
    "customers": Table((same("customer_id", integer), same("name", nonempty),
                        same("region", upper), same("created_date", ymd)), ("customer_id",)),
    "products": Table((same("product_id", integer), same("sku", upper),
                       same("category", upper), Column("list_price", "list_price_cents", money_cents, cents)),
                       ("product_id",)),
    "orders": Table((same("order_id", integer), same("customer_id", integer),
                     same("order_date", ymd), same("status", upper)), ("order_id",)),
    "order_lines": Table((same("order_id", integer), same("line_number", integer),
                          same("product_id", integer), same("quantity", integer),
                          Column("unit_price", "unit_price_cents", money_cents, cents)),
                          ("order_id", "line_number")),
}

STATUSES = {"COMPLETED", "CANCELLED", "RETURNED"}
REGIONS = {"NORTH", "SOUTH", "EAST", "WEST"}
