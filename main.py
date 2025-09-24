# Request Traffic API Script
import polars as pl
from dotenv import load_dotenv
from loguru import logger

import fairq_data_traffic_api
from fairq_data_traffic_api.api_utils import (
    apply_berlin_time,
    fetch_data,
    get_access_token,
)
from fairq_data_traffic_api.db_connect import send_data_clickhouse

load_dotenv()

version = fairq_data_traffic_api.__version__

logger.info(f"This is fairq-data-traffic-api main.py - version {version}")

# Get access token
token = get_access_token()

# Fetch data
data = fetch_data(token)

# Load data into Polars DataFrame
df_full = pl.DataFrame(data)
rows, columns = df_full.shape
logger.info(f"Raw DataFrame dimensions: {rows} rows, {columns} columns")

# Transform Dataframe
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
df_transformed = df_full.select(columns_to_select)
df_transformed = df_transformed.with_columns(pl.lit("API").alias("data_source"))
df_transformed = apply_berlin_time(df_transformed)

# Send Data to Clickhouse
send_data_clickhouse(df_transformed, "traffic_det_observations")
