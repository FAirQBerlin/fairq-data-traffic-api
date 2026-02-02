import polars as pl
from pyproj import Transformer

from fairq_data_traffic_api.db_connect import (
    db_connect,
    fetch_sql_file_results,
    send_data_clickhouse,
)

scale = 100_000


def update_traffic_mapping_teu_cam() -> None:
    with db_connect(database="fairq_raw") as db:
        tmtc_df = fetch_sql_file_results(
            db, "sql/extract_raw_traffic_mapping_teu_cam.sql", return_last_only=True
        )

    if tmtc_df is None or isinstance(tmtc_df, list):
        raise RuntimeError

    # transform step
    tmtc_df = tmtc_df.with_columns(
        pl.col("TEU").cast(pl.Utf8),
        pl.col("WBK").cast(pl.Utf8),
        pl.col("longitude").cast(pl.Int32, strict=False),
        pl.col("latitude").cast(pl.Int32, strict=False),
    )

    tmtc_df = tmtc_df.with_columns(
        (pl.col("longitude") / scale).cast(pl.Float64),
        (pl.col("latitude") / scale).cast(pl.Float64),
    )

    # WGS84 (lon/lat) -> EPSG:25833 (x/y)
    transformer = Transformer.from_crs(4326, 25833, always_xy=True)

    # split mapping df into "ok" and null-coordinates
    tmtc_ok = tmtc_df.filter(pl.col("longitude").is_not_null() & pl.col("latitude").is_not_null())
    tmtc_null = tmtc_df.filter(pl.col("longitude").is_null() | pl.col("latitude").is_null())

    x, y = transformer.transform(tmtc_ok["longitude"].to_list(), tmtc_ok["latitude"].to_list())
    tmtc_ok = tmtc_ok.with_columns(
        pl.Series("x", x).round(0).cast(pl.Int32),
        pl.Series("y", y).round(0).cast(pl.Int32),
    )

    tmtc_out = pl.concat(
        [
            tmtc_ok,
            tmtc_null.with_columns(
                pl.lit(None).cast(pl.Int32).alias("x"), pl.lit(None).cast(pl.Int32).alias("y")
            ),
        ]
    )

    tmtc_out = tmtc_out.with_columns(
        (pl.col("longitude") * scale).round(0).cast(pl.Int32),
        (pl.col("latitude") * scale).round(0).cast(pl.Int32),
    )

    # load step
    send_data_clickhouse(tmtc_out, "traffic_mapping_teu_cam")
