import sys

from loguru import logger

import fairq_data_traffic_api
from fairq_data_traffic_api.thermicams_mapping_etl import load_wbk_mapping
from fairq_data_traffic_api.thermicams_traffic_api_etl import (
    run_thermicam_api_etl,
)

# Set up logging (info --> sstdout)
logger.remove()
logger.add(sys.stdout, level="INFO")

if __name__ == "__main__":
    version = fairq_data_traffic_api.__version__
    logger.info(f"This is fairq-data-traffic-api main.py - version {version}")

    run_thermicam_api_etl()
    load_wbk_mapping()
