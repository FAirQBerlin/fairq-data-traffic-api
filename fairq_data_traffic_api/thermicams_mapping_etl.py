import pandas as pd
import polars as pl
import polars.selectors as cs
import requests as rq
from dotenv import load_dotenv
from loguru import logger

from fairq_data_traffic_api.api_utils import get_env_var
from fairq_data_traffic_api.db_connect import send_data_clickhouse

http_status_ok = 200
xlsx_path = "./data/Mapping-Tabelle.von.TEUs.zu.WBKs.xlsx"
error_missing_column = "Missing columns in metadata:"
error_api_payload = "Thermicam metadata endpoint returned empty/non-list payload."


def _read_wbk_teu_xlsx(xlsx_path: str) -> pl.DataFrame:
    """
    Read 'Mapping-Tabelle.von.TEUs.zu.WBKs.xlsx' and keep 'WBK Nr. intern VUDB' as 'WBK' and 'TEU'
    columns.
    """
    mapping_df_pd = pd.read_excel(
        xlsx_path,
        skiprows=1,  # column names are in row 2
        usecols=["WBK Nr. intern VUDB", "TEU"],
        dtype={
            "WBK Nr. intern VUDB": "string",
            "TEU": "string",
        },
    )

    mapping_df = pl.from_pandas(mapping_df_pd)

    required = ["WBK Nr. intern VUDB", "TEU"]
    missing = [c for c in required if c not in mapping_df.columns]
    if missing:
        raise ValueError(error_missing_column, missing)

    return (
        mapping_df.select([pl.col("WBK Nr. intern VUDB"), pl.col("TEU")])
        .rename({"WBK Nr. intern VUDB": "WBK"})
        .with_columns(
            pl.col("WBK"),
            pl.col("TEU"),
        )
    )


def _fetch_thermicam_metadata_df(
    session: rq.Session, api_base_url: str, headers: dict[str, str]
) -> pl.DataFrame:
    """
    Fetch sensorId (WBK ID) together with longitude and latitude from metadata endpoint.
    """
    url = f"{api_base_url.rstrip('/')}/thermicam/metadata"
    logger.info(f"Fetching thermicam metadata: GET {url}")

    resp = session.get(url=url, headers=headers, timeout=60)
    if resp.status_code != http_status_ok:
        raise RuntimeError(resp.text)

    payload = resp.json()

    if not isinstance(payload, list) or not payload:
        raise RuntimeError(error_api_payload)

    meta = pl.from_dicts(payload)

    required = ["sensorId", "longitude", "latitude"]
    missing = [c for c in required if c not in meta.columns]
    if missing:
        raise RuntimeError(error_missing_column, missing)

    meta = meta.select(required).with_columns(
        pl.col("sensorId").cast(pl.Utf8),
        pl.col("longitude").cast(pl.Float64, strict=False),
        pl.col("latitude").cast(pl.Float64, strict=False),
    )
    scale = 100_000

    meta = meta.with_columns(
        (pl.col("longitude") * scale).round(0).cast(pl.Int64),
        (pl.col("latitude") * scale).round(0).cast(pl.Int64),
    )

    return meta


def load_wbk_mapping(*, send_clickhouse: bool = True):
    """
    Load mapping from excel file and join with coordinates from metadata endpoint, then
    load into the database.
    """
    load_dotenv()

    api_base_url = get_env_var("API_THERMICAMS_URL")
    client_id = get_env_var("API_THERMICAMS_CLIENT_ID")
    client_secret = get_env_var("API_THERMICAMS_CLIENT_SECRET")
    token_url = get_env_var("API_THERMICAMS_TOKEN_URL")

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

    mapping = _read_wbk_teu_xlsx(xlsx_path)

    headers = {"Authorization": f"{token_type} {access_token}"}
    meta = _fetch_thermicam_metadata_df(session, api_base_url, headers)

    joined = (
        mapping.join(meta, left_on="WBK", right_on="sensorId", how="full")
        .select(["TEU", "sensorId", "longitude", "latitude"])
        .rename({"sensorId": "WBK"})
        .filter(~(pl.col("TEU").is_null() & pl.col("WBK").is_null()))
    )  # drop rows where both TEU and WBK are null

    joined = joined.with_columns(
        [
            cs.string().fill_null(""),
        ]
    )

    if send_clickhouse:
        send_data_clickhouse(
            df=joined, table_name="traffic_mapping_teu_cam", schema_name="fairq_raw"
        )
        logger.info("WBK coords written to ClickHouse table: traffic_mapping_teu_cam")
        return None

    logger.info("send_clickhouse=False: skipping ClickHouse load for WBK coords step.")
    return joined
