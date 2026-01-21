from loguru import logger

import fairq_data_traffic_api
from fairq_data_traffic_api.db_connect import db_connect, run_sql_file


def run_traffic_features_etl() -> None:
    with db_connect() as client:
        run_sql_file(client, "sql/etl_features.sql")


if __name__ == "__main__":
    version = fairq_data_traffic_api.__version__
    logger.info(f"This is fairq-data-traffic-api main.py - version {version}")

    run_traffic_features_etl()
