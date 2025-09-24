import polars as pl

from fairq_data_traffic_api.api_utils import apply_berlin_time


def test_apply_berlin_time():
    # Given test data
    test_data = {
        "mq_name": [
            "TEST1",
            "TEST2",
            "TEST3",
            "TEST4",
            "TEST5",
            "TEST6",
            "TEST7",
            "TEST8",
        ],
        "tag": [
            "2024-03-31T23:00:00.000Z",  # Near DST start boundary (end of that day in UTC)
            "2024-03-31T02:00:00.000Z",  # DST start morning in UTC
            "2024-10-27T01:00:00.000Z",  # DST end morning in UTC
            "2024-10-27T23:00:00.000Z",  # Late on DST end day in UTC
            "2024-07-01T00:00:00.000Z",  # Summertime
            "2024-12-01T00:00:00.000Z",  # Wintertime
            "2024-07-01T12:00:00.000Z",  # Summertime midday
            "2024-12-01T12:00:00.000Z",  # Wintertime midday
        ],
        "stunde": [23, 2, 1, 23, 0, 0, 12, 12],
    }

    df_test = pl.DataFrame(test_data)

    # Apply the Berlin time conversion
    df_converted = apply_berlin_time(df_test)

    # Expected results based on manual DST and timezone calculations
    expected_tag = [
        "2024-04-01",  # For TEST1
        "2024-03-31",  # For TEST2
        "2024-10-27",  # For TEST3
        "2024-10-28",  # For TEST4
        "2024-07-01",  # For TEST5
        "2024-12-01",  # For TEST6
        "2024-07-01",  # For TEST7
        "2024-12-01",  # For TEST8
    ]

    expected_stunden = [
        1,  # TEST1
        4,  # TEST2
        2,  # TEST3
        0,  # TEST4
        2,  # TEST5
        1,  # TEST6
        14,  # TEST7
        13,  # TEST8
    ]

    # Extract the converted columns
    converted_tag = df_converted["tag"].to_list()
    converted_stunden = df_converted["stunde"].to_list()

    assert (  # nosec
        converted_tag == expected_tag
    ), f"Expected tags {expected_tag} but got {converted_tag}"  # nosec
    assert (  # nosec
        converted_stunden == expected_stunden
    ), f"Expected stunden {expected_stunden} but got {converted_stunden}"  # nosec
