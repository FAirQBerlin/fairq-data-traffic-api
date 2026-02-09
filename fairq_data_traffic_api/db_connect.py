from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl
from clickhouse_driver import Client
from dotenv import load_dotenv
from loguru import logger

if TYPE_CHECKING:
    import pandas as pd


load_dotenv()


_COMMENT_BLOCK_RE = re.compile(r"/\*.*?\*/", flags=re.DOTALL)
_COMMENT_LINE_RE = re.compile(r"--.*?$", flags=re.MULTILINE)
_MAX_PREVIEW = 200
error_file_not_found = "SQL file not found:"


def db_connect(database: str | None = None) -> Client:
    """
    Return Client object for db connection to clickhouse.
    :return: Client object for db connection to clickhouse
    """
    return Client(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        database=database or os.getenv("DB_NAME_FEATURES"),
        user=os.getenv("DB_USERNAME"),
        password=os.getenv("DB_PASSWORD"),
        secure=True,
        verify=True,  # enable ssl verification
        ca_certs="certificates/INWT-IPA-CA.pem",
        settings={"use_numpy": True},
    )


def send_data_clickhouse(
    df: pl.DataFrame,
    table_name: str,
    mode: str = "replace",
    schema_name: str | None = None,
) -> None:
    """
    Send data of a given df to clickhouse.
    :param df: dataframe containing data to write to db
    :param mode: "insert", "replace", or "truncate". "insert" just inserts the data. "truncate"
    removes everything from the table first and then inserts the new data. "replace" inserts the
    data and then optimizes the table to remove all duplicates w.r.t. the order statement. Only
    allowed if the table engine is ReplacingMergeTree. Default in the repo is "replace".
    :param schema_name: name of db schema
    :param table_name: name of db table
    """
    schema_name = schema_name or os.getenv("DB_NAME_FEATURES")

    if schema_name is None:
        raise ValueError

    allowed_modes = ["insert", "replace", "truncate"]
    if mode not in allowed_modes:
        error_message = "Allowed modes are: " + ", ".join(allowed_modes)
        raise ValueError(error_message)

    if mode == "replace":
        check_for_replacing_merge_tree(table_name, schema_name)

    if mode == "truncate":
        with db_connect() as db:
            logger.info("Truncating table...")
            db.execute(f"truncate table {schema_name}.{table_name};")

    if df.height > 0:
        with db_connect(database=schema_name) as db:
            logger.info("Sending data to database...")
            pd_df = _to_writable_pandas(df)
            db.insert_dataframe(f"INSERT INTO {schema_name}.{table_name} VALUES", pd_df)

            if mode == "replace":
                logger.info("Optimizing table to remove duplicates...")
                db.execute(f"Optimize table {schema_name}.{table_name} final;")
            if materialized_view_exists(table_name, schema_name):
                logger.info("Optimize table processed by materialized view...")
                db.execute(f"Optimize table {schema_name}.{table_name}_processed final;")

            logger.info("Done <3")


class TableEngineError(Exception):
    """Exception raised when the table engine is not as expected."""

    def __init__(self, table_name, expected_engine):
        self.message = (
            f"Can't use 'replace' mode for table {table_name} since "
            f"the table engine is not {expected_engine}."
        )
        super().__init__(self.message)


def check_for_replacing_merge_tree(table_name: str, schema_name: str):
    """
    Check if target table has engine "check_for_replacing_merge_tree"; raise error if not.
    :param table_name: name of the table
    :param schema_name: name of the database schema
    """
    query = "SELECT engine FROM system.tables WHERE database = %(database)s AND name = %(table)s;"
    params = {"database": schema_name, "table": table_name}
    with db_connect() as db:
        logger.info("Checking if table engine is 'ReplacingMergeTree'...")
        result = db.execute(query, params)
        table_engine = result[0][0] if result else None

    if table_engine != "ReplacingMergeTree":
        raise TableEngineError(table_name, "ReplacingMergeTree")


def materialized_view_exists(table_name: str, schema_name: str):
    """
    Check if target table for materialized view exists, so
    it can be optimized after insert as well.
    :param table_name: name of the table
    :param schema_name: name of the database schema
    """
    with db_connect() as db:
        logger.info("Checking if materialized view exists ...")
        mv_exists = db.execute(f"exists {schema_name}.{table_name}_processed;")[0][0]
    return mv_exists == 1


def strip_sql_comments(sql: str) -> str:
    """Remove comments from SQL (-- and /* */)."""
    sql = _COMMENT_BLOCK_RE.sub("", sql)
    return _COMMENT_LINE_RE.sub("", sql)


def split_sql_statements(sql: str) -> list[str]:
    """
    Split SQL into statements by semicolons.
    """
    statements: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escape = False
    for char in sql:
        if escape:
            buf.append(char)
            escape = False
            continue
        if char == "\\":
            escape = True
            buf.append(char)
            continue
        if char == "'" and not in_double:
            in_single = not in_single
            buf.append(char)
            continue
        if char == '"' and not in_single:
            in_double = not in_double
            buf.append(char)
            continue
        if char == ";" and not in_single and not in_double:
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf.clear()
            continue
        buf.append(char)
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _resolve_sql_path(sql_file: str | Path) -> Path:
    path = Path(sql_file)
    if not path.is_absolute() and not path.exists():
        path = (Path(__file__).resolve().parent / path).resolve()
    if not path.exists():
        raise FileNotFoundError(error_file_not_found, path)
    return path


def load_sql_statements(
    sql_file: str | Path,
    *,
    encoding: str = "utf-8",
) -> list[str]:
    """
    Load a SQL file, strip comments, and split into executable statements.
    """
    path = _resolve_sql_path(sql_file)
    sql = path.read_text(encoding=encoding)
    sql = strip_sql_comments(sql)
    return split_sql_statements(sql)


def run_sql_file(
    client: Client,
    sql_file: str | Path,
    *,
    stop_on_error: bool = True,
) -> None:
    """
    Load SQL file and execute its statements sequentially in ClickHouse.

    :param client: Client, clickhouse_driver.Client instance
    :param sql_file: String, path to .sql file
    :param encoding: String, File encoding
    :param stop_on_error: Bool, if True, raise on first failure; otherwise continue
    """
    statements = load_sql_statements(sql_file)
    if not statements:
        logger.info(f"No SQL statements found in {sql_file}")
        return

    logger.info(f"Executing {len(statements)} statement(s)")

    try:
        for idx, stmt in enumerate(statements, start=1):
            client.execute(stmt)
            logger.info(f"Executed statement {idx}/{len(statements)}")
    except Exception as exc:
        preview = stmt.replace("\n", " ")
        if len(preview) > _MAX_PREVIEW:
            preview = f"{preview[:_MAX_PREVIEW]}…"

        message = f"Error executing statement {idx}/{len(statements)}: {preview}"

        if stop_on_error:
            raise RuntimeError(message) from exc

        logger.error("%s", message)
        logger.exception("Statement failed with %s", type(exc).__name__)


def fetch_sql_file_results(
    client: Client,
    sql_file: str | Path,
    *,
    stop_on_error: bool = True,
    return_last_only: bool = False,
) -> list[pl.DataFrame] | pl.DataFrame | None:
    """
    Execute SQL statements from a file and return result sets as Polars DataFrames.

    :param client: Client, clickhouse_driver.Client instance
    :param sql_file: String, path to .sql file
    :param stop_on_error: Bool, if True, raise on first failure; otherwise continue
    :param return_last_only: Bool, if True, return only the last DataFrame; otherwise return all
    :return: List of Polars DataFrames, single DataFrame, or None if no results
    """
    statements = load_sql_statements(sql_file)

    if not statements:
        logger.info(f"No SQL statements found in {sql_file}")
        return None

    logger.info(f"Executing {len(statements)} statement(s)")

    results: list[pl.DataFrame] = []

    try:
        for idx, stmt in enumerate(statements, start=1):
            rows, cols_with_types = client.execute(stmt, with_column_types=True)
            cols = [c for c, _t in cols_with_types]

            if cols and rows is not None:
                df = pl.DataFrame(rows, schema=cols, orient="row")
                results.append(df)

            logger.info(f"Executed statement {idx}/{len(statements)}")

    except Exception as exc:
        preview = stmt.replace("\n", " ")
        if len(preview) > _MAX_PREVIEW:
            preview = f"{preview[:_MAX_PREVIEW]}…"

        message = f"Error executing statement {idx}/{len(statements)}: {preview}"

        if stop_on_error:
            raise RuntimeError(message) from exc

        logger.error("%s", message)

    if not results:
        return None

    return results[-1] if return_last_only else results


def _to_writable_pandas(df: pl.DataFrame) -> pd.DataFrame:
    pd_df = df.to_pandas(use_pyarrow_extension_array=False)

    for c in pd_df.columns:
        s = pd_df[c]
        if str(s.dtype).startswith("string"):
            s = s.astype("object")
        pd_df[c] = np.array(s.to_numpy(copy=True), copy=True)

    return pd_df
