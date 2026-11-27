"""Turn arbitrary CSV headers and file names into safe, readable SQL identifiers.

Identifiers are lower snake_case, at most 63 bytes (Postgres limit), never start with a digit,
avoid common SQL keywords (so LLM-written SQL does not need quoting), and are unique.
"""

import re
import unicodedata
from pathlib import PurePath

MAX_IDENT = 63

# Words an LLM is likely to leave unquoted that would break a query if used as a column/table name.
_RESERVED = {
    "all",
    "and",
    "any",
    "as",
    "asc",
    "between",
    "by",
    "case",
    "cast",
    "check",
    "column",
    "constraint",
    "create",
    "cross",
    "current_date",
    "current_time",
    "current_timestamp",
    "current_user",
    "default",
    "delete",
    "desc",
    "distinct",
    "do",
    "drop",
    "else",
    "end",
    "except",
    "false",
    "fetch",
    "for",
    "foreign",
    "from",
    "full",
    "grant",
    "group",
    "having",
    "in",
    "inner",
    "insert",
    "intersect",
    "into",
    "is",
    "join",
    "key",
    "left",
    "like",
    "limit",
    "natural",
    "not",
    "null",
    "offset",
    "on",
    "only",
    "or",
    "order",
    "outer",
    "primary",
    "references",
    "right",
    "select",
    "table",
    "then",
    "to",
    "true",
    "union",
    "unique",
    "update",
    "user",
    "using",
    "values",
    "when",
    "where",
    "window",
    "with",
}


def to_identifier(raw: str, *, fallback: str = "col") -> str:
    text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode()
    # Split camelCase ("orderDate" -> "order_Date") before lowercasing.
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text)
    ident = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or fallback
    if ident[0].isdigit():
        ident = f"{fallback}_{ident}"
    if ident in _RESERVED:
        ident = f"{ident}_{fallback}"
    return ident[:MAX_IDENT].rstrip("_")


def unique_identifiers(raw_names: list[str], *, fallback: str = "col") -> list[str]:
    """Normalize a list of names, de-duplicating with numeric suffixes (amount, amount_2, ...)."""
    seen: set[str] = set()
    out: list[str] = []
    for i, raw in enumerate(raw_names, start=1):
        base = to_identifier(raw, fallback=fallback) if raw.strip() else f"{fallback}_{i}"
        name, n = base, 2
        while name in seen:
            suffix = f"_{n}"
            name = base[: MAX_IDENT - len(suffix)] + suffix
            n += 1
        seen.add(name)
        out.append(name)
    return out


def table_name_from_filename(filename: str) -> str:
    return to_identifier(PurePath(filename).stem, fallback="table")


def singular(name: str) -> str:
    """Naive English singular for table names: customers -> customer, categories -> category."""
    if name.endswith("ies") and len(name) > 4:
        return name[:-3] + "y"
    if name.endswith(("sses", "xes", "ches", "shes")):
        return name[:-2]
    if name.endswith("s") and not name.endswith("ss"):
        return name[:-1]
    return name
