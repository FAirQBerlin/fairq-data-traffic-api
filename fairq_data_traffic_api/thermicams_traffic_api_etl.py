import polars as pl
import polars.selectors as cs
import requests as rq
from dotenv import load_dotenv
from loguru import logger

from fairq_data_traffic_api.api_utils import build_thermicam_params, get_env_var
from fairq_data_traffic_api.db_connect import send_data_clickhouse


def run_thermicam_api_etl(params=None, *, send_clickhouse: bool = True):
    """
    ETL pipeline for Thermicams Traffic API:
    - extract thermicam data of todays + yesterdays hours
    - transform to Pandas DataFrame
    - load into clickhouse
    """

    if params is None:
        params = build_thermicam_params()

    load_dotenv()

    api_base_url = get_env_var("API_THERMICAMS_URL")
    client_id = get_env_var("API_THERMICAMS_CLIENT_ID")
    client_secret = get_env_var("API_THERMICAMS_CLIENT_SECRET")
    token_url = get_env_var("API_THERMICAMS_TOKEN_URL")
    http_status_ok = 200

    session = rq.Session()
    max_retries = rq.adapters.Retry(
        total=3,
        backoff_factor=0.1,
        status_forcelist=[502, 503, 504],
        allowed_methods={"GET", "POST"},
    )
    session.mount("https://", rq.adapters.HTTPAdapter(max_retries=max_retries))

    logger.info("Requesting authentication token..")

    auth_response = session.post(
        url=token_url,
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=60,
    )

    if auth_response.status_code != http_status_ok:
        raise RuntimeError(auth_response.text)

    auth_dict = auth_response.json()
    access_token = auth_dict["access_token"]
    token_type = auth_dict["token_type"]

    # fetch data: hours today + yesterday
    response = session.get(
        url=f"{api_base_url}/thermicam",
        params=params,
        headers={
            "Authorization": f"{token_type} {access_token}",
        },
        timeout=600,
    )

    if response.status_code != http_status_ok:
        raise RuntimeError(response.text)

    data = response.json()

    if not data:
        msg = "Thermicams Traffic API returned an empty dataset."
        raise RuntimeError(msg)

    thermicams = (
        pl.from_dicts(data)
        .with_columns(pl.lit("CAM").alias("data_source"))
        .with_columns(
            [
                cs.numeric().fill_null(-1).fill_nan(-1),
                cs.string().fill_null(""),
            ]
        )
    )

    if send_clickhouse:
        send_data_clickhouse(
            df=thermicams, table_name="traffic_thermicam_observations", schema_name="fairq_raw"
        )
        logger.info("Thermicams Traffic API processing completed successfully.")
        return None

    logger.info("send_clickhouse=False: skipping ClickHouse load.")
    return thermicams
