import polars as pl
from dotenv import load_dotenv
from loguru import logger

from fairq_data_traffic_api.api_utils import (
    apply_berlin_time,
    fetch_data,
    get_access_token,
)
from fairq_data_traffic_api.db_connect import send_data_clickhouse


def run_traffic_api_etl():
    """
    Runs the FairQ traffic API pipeline:
    1. Get access token
    2. Fetch API data
    3. Transform into Polars DataFrame
    4. Apply Berlin time + formatting
    5. Send to ClickHouse
    """

    load_dotenv()

    # Get access token
    token = get_access_token()

    # Fetch data
    data = fetch_data(token)

    # Load raw data into Polars DataFrame
    df_full = pl.DataFrame(data)
    rows, columns = df_full.shape
    logger.info(f"Raw DataFrame dimensions: {rows} rows, {columns} columns")

    # Transform DataFrame
    columns_to_select = [
        pl.col("mqName").alias("mq_name"),
        pl.col("day").alias("tag"),
        pl.col("hourOfDay").alias("stunde"),
        pl.col("pctg"),
        pl.col("qKfzMqHr").alias("q_kfz_mq_hr"),
        pl.col("vKfzMqHr").alias("v_kfz_mq_hr"),
        pl.col("qPkwMqHr").alias("q_pkw_mq_hr"),
        pl.col("vPkwMqHr").alias("v_pkw_mq_hr"),
        pl.col("qLkwMqHr").alias("q_lkw_mq_hr"),
        pl.col("vLkwMqHr").alias("v_lkw_mq_hr"),
        pl.col("corr_dets"),
        pl.col("corr_hist"),
    ]

    df_transformed = df_full.select(columns_to_select).with_columns(
        pl.lit("API").alias("data_source")
    )

    df_transformed = apply_berlin_time(df_transformed)

    # Send Data to Clickhouse
    send_data_clickhouse(
        df=df_transformed, table_name="traffic_det_observations", schema_name="fairq_raw"
    )

    logger.info("Traffic API processing completed successfully.")
