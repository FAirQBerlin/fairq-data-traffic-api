import os
from datetime import datetime, timedelta, timezone

import pandas as pd
import polars as pl
import pytz
import requests
from loguru import logger
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def get_access_token():
    """
    Request an access token using client credentials and return it.

    Returns:
        str: Access token as a string.

    Raises:
        requests.RequestException: An error occurred while trying to retrieve the access token.
    """
    logger.info("Requesting access token from API")

    payload = {
        "grant_type": "client_credentials",
        "client_id": os.getenv("API_CLIENT_ID"),
        "client_secret": os.getenv("API_CLIENT_SECRET"),
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    try:
        response = requests.post(
            os.getenv("API_TOKEN_URL"), headers=headers, data=payload, timeout=10
        )
        response.raise_for_status()  # Will stop the script if the response is an error
        token = response.json()["access_token"]
    except requests.RequestException as e:
        logger.error(f"Failed to retrieve access token: {e}")
        raise
    else:
        logger.info("Access token received successfully")
        return token


def fetch_data(access_token, from_day=None, to_day=None):
    """
    Fetches data from the API within the specified date range.

    Args:
        access_token (str): Token for API authentication.
        from_day (str, optional): Start date in YYYY-MM-DD format. Defaults to yesterday if None.
        to_day (str, optional): End date in YYYY-MM-DD format. Defaults to from_day if None.

    Returns:
        dict: JSON response from the API.

    Raises:
        requests.HTTPError: If an HTTP error occurs during API calls.
        requests.ConnectionError: If a connection error occurs during API calls.
        requests.Timeout: If the request times out.
    """
    logger.info(f"Fetching data for from_day {from_day} to to_day {to_day}")

    if from_day is None or to_day is None:
        logger.info("Calculate yesterday's date because from_day and to_day was not provided")
        yesterday = datetime.now(tz=timezone.utc) - timedelta(days=1)
        from_day = yesterday.strftime("%Y-%m-%d")
        to_day = from_day

    logger.info(f"Fetching data with resolved dates: from_day={from_day}, to_day={to_day}")

    api_url = os.getenv("API_URL")
    if not api_url:
        logger.error("API_URL environment variable is not set.")
        raise ValueError

    session = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[500, 502, 503, 504],
        raise_on_status=False,
    )

    adapter = HTTPAdapter(max_retries=retries)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    params = {"fromDay": from_day, "toDay": to_day}
    timeout = 60  # seconds

    try:
        response = session.get(api_url, headers=headers, params=params, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        logger.info(f"Successfully received response with status code {response.status_code}.")

        _raise_if_json_empty(data)

    except (requests.HTTPError, requests.ConnectionError, requests.Timeout) as e:
        logger.error(f"Failed to fetch data due to network/HTTP error: {type(e).__name__} - {e}")
        raise

    except ValueError:
        logger.error("The JSON data was empty")
        raise

    else:
        logger.info("Data fetched and JSON parsed successfully.")
        return data


def _raise_if_json_empty(data):
    """Raises ValueError if the provided data structure is empty."""
    if not data:
        # The actual raise happens here, outside the original try block's main flow
        raise ValueError


def convert_to_berlin_time(tag, stunde):
    """
    Convert UTC datetime to Berlin time.
    :param tag: ISO 8601 UTC datetime string (e.g., "2024-12-16T15:00:00.000Z")
    :param stunde: Integer hour (0-23)
    :return: Tuple of Berlin date (str) and hour (int)
    """
    # Define the timezones
    utc = pytz.utc
    berlin = pytz.timezone("Europe/Berlin")
    first_hour = 0
    last_hour = 23

    # Parse the tag column (full datetime) as a UTC-aware datetime
    try:
        dt_utc = datetime.strptime(tag, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=utc)
    except ValueError as e:
        error_msg = f"Invalid datetime format for tag: {tag}"
        raise ValueError(error_msg) from e

    # Replace the hour, ensuring it's valid
    if not (first_hour <= stunde <= last_hour):
        error_msg = f"Invalid hour provided: {stunde}. Must be between 0 and 23."
        raise ValueError(error_msg)

    # Replace the hour
    dt_utc = dt_utc.replace(hour=stunde)

    # Convert to Berlin time, handling DST transitions explicitly
    dt_berlin = dt_utc.astimezone(berlin)

    # Extract Berlin date and hour
    tag_berlin = dt_berlin.strftime("%Y-%m-%d")
    stunde_berlin = dt_berlin.hour
    return tag_berlin, stunde_berlin


def apply_berlin_time(df: pl.DataFrame) -> pl.DataFrame:
    """
    Convert 'tag' and 'stunde' columns of a DataFrame to their 'Berlin time' equivalents.
    :param df: DataFrame containing 'tag' and 'stunde' columns.
    :returns df_updated: Updated DataFrame with converted 'tag' and 'stunde' columns.
    """

    # Extract necessary columns from the DataFrame
    tags = df["tag"]
    stunden = df["stunde"]

    # Convert each (tag, stunde) pair using convert_to_berlin_time
    berlin_time_data = [
        convert_to_berlin_time(tag, st) for tag, st in zip(tags, stunden, strict=False)
    ]

    # Unpack the tuple results into separate lists
    tag_berlin_list, stunde_berlin_list = zip(*berlin_time_data, strict=False)

    # Create a modified DataFrame with updated columns
    return df.with_columns(
        [
            pl.Series("tag", tag_berlin_list),
            pl.Series("stunde", stunde_berlin_list),
        ]
    )


def build_thermicam_params(
    *,
    now_utc: pd.Timestamp | None = None,
) -> dict[str, str | int]:
    """
    Build request parameters for the Thermicam API for the last 24 hours.

    :param now_utc: Optional UTC timestamp to anchor the window. Defaults to current UTC hour.
    :returns dict[str, str | int]: Parameters dict for the Thermicam API request.
    """
    if now_utc is None:
        now_utc = pd.Timestamp.utcnow().floor("h")

    yesterday_utc = now_utc - timedelta(hours=24)

    params: dict[str, str | int] = {
        "fromDay": yesterday_utc.date().isoformat(),
        "toDay": now_utc.date().isoformat(),
        "fromHour": yesterday_utc.hour,
        "toHour": now_utc.hour,
        "downloadFormat": "JSON",
    }

    logger.info(
        f"""
        Fetching Thermicam data for last 24h: {params["fromDay"]} {params["fromHour"]}:00
        to {params["toDay"]} {params["toHour"]}:00
        """
    )

    return params


def get_env_var(var_name: str, default_value=None) -> str:
    value = os.getenv(var_name, default_value)
    if value is None:
        logger.error(f"Environment variable {var_name} is not set and has no default value.")
        msg = f"Environment variable {var_name} is not set and has no default value."
        raise ValueError(msg)
    return value
