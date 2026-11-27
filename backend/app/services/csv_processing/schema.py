"""Read a CSV with pandas and infer a typed schema from the actual values.

All values are read as strings first (no pandas guessing), then each column gets the narrowest
type that every non-empty value satisfies. Money stays NUMERIC (exact decimal), never float,
so sums like revenue are exact.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import pandas as pd

from app.core.errors import UnsupportedFileError
from app.services.csv_processing.naming import unique_identifiers
from app.services.ingestion.validators import decode_text

_INT = re.compile(r"^[+-]?\d+$")
_DEC = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$")
_BOOL = {"true", "false", "yes", "no", "t", "f", "y", "n"}
_BIGINT_MAX = 2**63 - 1

SQL_TYPES = {
    "integer": "BIGINT",
    "numeric": "NUMERIC",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
    "text": "TEXT",
}
ENUM_MAX_DISTINCT = 25  # small text columns: list every value so SQL generation uses exact spellings


@dataclass
class ColumnProfile:
    name: str  # SQL identifier
    original_name: str  # header as written in the file
    type: str  # integer | numeric | boolean | date | timestamp | text
    nullable: bool
    unique: bool
    distinct_count: int
    null_count: int
    sample_values: list[str] = field(default_factory=list)
    enum_values: list[str] | None = None
    min_value: str | None = None
    max_value: str | None = None

    @property
    def sql_type(self) -> str:
        return SQL_TYPES[self.type]

    def as_catalog(self) -> dict:
        d = {
            "name": self.name,
            "original_name": self.original_name,
            "type": self.type,
            "sql_type": self.sql_type,
            "nullable": self.nullable,
            "unique": self.unique,
            "distinct_count": self.distinct_count,
            "null_count": self.null_count,
            "sample_values": self.sample_values,
        }
        if self.enum_values is not None:
            d["enum_values"] = self.enum_values
        if self.min_value is not None:
            d["min"], d["max"] = self.min_value, self.max_value
        return d


@dataclass
class ParsedCsv:
    columns: list[ColumnProfile]
    rows: list[list[str | None]]  # cleaned strings, None for empty
    delimiter: str


def _sniff_delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:50])
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _is_valid_date(v: str) -> bool:
    try:
        date.fromisoformat(v)
        return True
    except ValueError:
        return False


def _is_valid_ts(v: str) -> bool:
    try:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _is_bigint(v: str) -> bool:
    return bool(_INT.match(v)) and abs(int(v)) <= _BIGINT_MAX


def infer_type(values: list[str]) -> str:
    """Narrowest type satisfied by all non-empty values."""
    if not values:
        return "text"
    # Codes with leading zeros ("007", "0123.5") are identifiers: numeric storage would lose the zeros.
    if any(re.match(r"^[+-]?0\d", v) for v in values):
        return "text"
    if all(_is_bigint(v) for v in values):
        return "integer"
    if all(_DEC.match(v) for v in values):
        return "numeric"
    if all(v.lower() in _BOOL for v in values) and len({v.lower() for v in values}) <= 2:
        return "boolean"
    if all(_DATE.match(v) and _is_valid_date(v) for v in values):
        return "date"
    if all(_TS.match(v) and _is_valid_ts(v) for v in values):
        return "timestamp"
    return "text"


def _sort_key(type_: str):
    if type_ in ("integer", "numeric"):
        return lambda v: Decimal(v)
    return lambda v: v  # ISO dates/timestamps sort correctly as strings


def parse_csv(data: bytes, filename: str) -> ParsedCsv:
    text = decode_text(data)
    if not text.strip():
        raise UnsupportedFileError(f"'{filename}' is empty.")
    delimiter = _sniff_delimiter(text)
    try:
        df = pd.read_csv(
            io.StringIO(text),
            sep=delimiter,
            dtype=str,
            keep_default_na=False,
            na_filter=False,
            skipinitialspace=True,
            engine="python",
        )
    except (pd.errors.ParserError, pd.errors.EmptyDataError, csv.Error) as exc:
        raise UnsupportedFileError(f"Could not parse '{filename}' as CSV: {exc}") from exc

    if df.shape[1] == 0:
        raise UnsupportedFileError(f"'{filename}' has no columns.")
    if df.shape[0] == 0:
        raise UnsupportedFileError(f"'{filename}' has a header but no data rows.")
    original = [str(c).strip() for c in df.columns]
    if any(o.startswith("Unnamed:") for o in original) and all(o.startswith("Unnamed:") for o in original):
        raise UnsupportedFileError(f"'{filename}' has no header row.")
    names = unique_identifiers(["" if o.startswith("Unnamed:") else o for o in original])

    # Strip whitespace; empty strings become NULL.
    cleaned = [[(v.strip() or None) for v in row] for row in df.itertuples(index=False, name=None)]
    columns: list[ColumnProfile] = []
    for idx, (name, orig) in enumerate(zip(names, original, strict=True)):
        col_vals = [r[idx] for r in cleaned]
        present = [v for v in col_vals if v is not None]
        type_ = infer_type(present)
        distinct = sorted(set(present), key=_sort_key(type_))
        nulls = len(col_vals) - len(present)
        prof = ColumnProfile(
            name=name,
            original_name=orig or name,
            type=type_,
            nullable=nulls > 0,
            unique=len(distinct) == len(present) and nulls == 0,
            distinct_count=len(distinct),
            null_count=nulls,
            sample_values=list(dict.fromkeys(present))[:5],
        )
        if type_ in ("integer", "numeric", "date", "timestamp") and distinct:
            prof.min_value, prof.max_value = distinct[0], distinct[-1]
        if type_ in ("text", "boolean") and 0 < len(distinct) <= ENUM_MAX_DISTINCT:
            prof.enum_values = distinct
        columns.append(prof)
    return ParsedCsv(columns=columns, rows=cleaned, delimiter=delimiter)


def _id_like(name: str) -> bool:
    return name == "id" or name.endswith(("_id", "_key", "_code", "_no", "_number"))


def detect_primary_key(columns: list[ColumnProfile], table_name: str) -> str | None:
    """A unique, non-null, id-like column. Prefer '<singular>_id' / 'id', then the first id-like."""
    from app.services.csv_processing.naming import singular

    candidates = [c for c in columns if c.unique and c.type in ("integer", "text")]
    if not candidates:
        return None
    preferred = {"id", f"{singular(table_name)}_id", f"{table_name}_id"}
    for c in candidates:
        if c.name in preferred:
            return c.name
    for c in candidates:
        if _id_like(c.name):
            return c.name
    # Fall back to the first column only if it is unique and looks like a key (not a measure).
    first = columns[0]
    if first in candidates and first.type == "text":
        return first.name
    return None
