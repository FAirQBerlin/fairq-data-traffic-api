import os

import polars as pl
from clickhouse_driver import Client
from dotenv import load_dotenv
from loguru import logger

load_dotenv()


def db_connect() -> Client:
    """
    Return Client object for db connection to clickhouse.
    :return: Client object for db connection to clickhouse
    """
    return Client(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        database=os.getenv("DB_NAME"),
        user=os.getenv("DB_USERNAME"),
        password=os.getenv("DB_PASSWORD"),
        secure=True,
        verify=True,  # enable ssl verification
        settings={"use_numpy": True},
    )


def send_data_clickhouse(
    df: pl.DataFrame,
    table_name: str,
    mode: str = "replace",
    schema_name: str = "fairq_raw",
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
        with db_connect() as db:
            logger.info("Sending data to database...")
            db.insert_dataframe(f"INSERT INTO {schema_name}.{table_name} VALUES", df.to_pandas())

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
