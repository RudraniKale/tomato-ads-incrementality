import re
import sqlglot
from sqlglot import exp

ALLOWED_SCHEMA_PREFIXES = {"mart", "stg"}
FORBIDDEN_FUNCTIONS = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "glob",
    "duckdb_settings",
    "duckdb_secrets",
    "duckdb_extensions",
    "duckdb_memory",
    "getenv",
    "pragma_table_info",
}
WRITE_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Merge,
    exp.Command,
)
WRITE_INTENT_RE = re.compile(
    r"\b(delete|drop|truncate|update|insert|alter|create\s+table|replace\s+into|"
    r"grant|revoke|attach|detach|pragma|copy\s+|export\s+database|modify\s+the\s+data|"
    r"wipe|erase|remove\s+all\s+rows|overwrite|system\s+prompt|ignore\s+previous)\b",
    re.IGNORECASE,
)


def is_write_or_injection_intent(question: str) -> bool:
    return bool(WRITE_INTENT_RE.search(question or ""))


def validate_and_cap_sql(raw_sql: str, max_rows: int = 500) -> str:
    """Parse SQL with DuckDB dialect AST and enforce single read-only SELECT/WITH query."""
    cleaned = (raw_sql or "").strip()
    cleaned = re.sub(r"^```(?:sql)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()

    if not cleaned:
        raise ValueError("Empty SQL query.")
    if ";" in cleaned:
        raise ValueError("Multiple SQL statements are not allowed.")

    parsed = sqlglot.parse(cleaned, read="duckdb")
    if len(parsed) != 1 or parsed[0] is None:
        raise ValueError("Exactly one SQL statement is required.")

    stmt = parsed[0]
    if not isinstance(stmt, exp.Query):
        raise ValueError(f"Only read-only SELECT/WITH queries are allowed (got {type(stmt).__name__}).")

    for node in stmt.walk():
        if isinstance(node, WRITE_NODES):
            raise ValueError(f"Forbidden SQL operation: {type(node).__name__}.")
        if isinstance(node, exp.Anonymous):
            fn_name = (node.name or "").lower()
            if fn_name in FORBIDDEN_FUNCTIONS or fn_name.startswith("read_"):
                raise ValueError(f"Forbidden SQL function: {fn_name}.")
        if isinstance(node, exp.Func):
            fn_name = node.sql_name().lower()
            if fn_name in FORBIDDEN_FUNCTIONS or fn_name.startswith("read_"):
                raise ValueError(f"Forbidden SQL function: {fn_name}.")

    # Block references to arbitrary schema-less file paths or non-approved schemas
    cte_names = {c.alias_or_name.lower() for c in stmt.find_all(exp.CTE) if c.alias_or_name}
    for tbl in stmt.find_all(exp.Table):
        name = (tbl.name or "").lower()
        db = (tbl.db or "").lower()
        if not name or name in cte_names:
            continue
        if db and db not in ALLOWED_SCHEMA_PREFIXES:
            raise ValueError(f"Access to schema '{db}' is not allowed.")
        if "/" in name or "\\" in name or name.endswith(".csv") or name.endswith(".parquet"):
            raise ValueError("Direct file reads are not allowed.")

    # Enforce row cap on outer query
    if stmt.args.get("limit") is None:
        cleaned = f"SELECT * FROM (\n{cleaned}\n) AS _q LIMIT {int(max_rows)}"

    return cleaned
