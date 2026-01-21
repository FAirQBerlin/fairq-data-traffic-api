-- only insert entries that do not yet exist in the mapping table
INSERT INTO fairq_features.traffic_mapping_teu_cam (id, mq_name, cameraId, lat_int, lon_int, x, y)
WITH
    te AS
    (
        SELECT
            mq_name,
            extract(mq_name, '^TE([0-9A-Za-z]+)$') AS id
        FROM fairq_raw.traffic_det_observations
        GROUP BY mq_name, id
    ),
    tc AS
    (
        SELECT
            cameraId,
            extract(cameraId, '^TC([0-9A-Za-z]+)$') AS id
        FROM fairq_raw.traffic_thermicam_observations
        GROUP BY cameraId, id
    ),
    ids AS
    (
        SELECT id FROM te
        UNION DISTINCT
        SELECT id FROM tc
    ),
    src AS
    (
        SELECT
            ids.id as id,
            te.mq_name,
            tc.cameraId, 
            mr.lat_int as lat_int,
            mr.lon_int as lon_int,
            mr.x as x,
            mr.y as y
        FROM ids
        LEFT JOIN te USING (id)
        LEFT JOIN tc USING (id)
        INNER JOIN fairq_raw.traffic_det_cross_sections_processed AS tdcsp
            ON te.mq_name = tdcsp.mq_short_name
        INNER JOIN fairq_features.mapping_reprojection AS mr
            ON (tdcsp.lat_int = mr.lat_int) AND (tdcsp.lon_int = mr.lon_int)
    )
SELECT *
FROM src
WHERE NOT EXISTS (
    SELECT 1
    FROM fairq_features.traffic_mapping_teu_cam tgt
    WHERE tgt.id = src.id
);

INSERT INTO fairq_features.traffic_mapping_teu_cam
  (id, mq_name, cameraId, lat_int, lon_int, x, y)
VALUES
  ('003', NULL, 'TC003', 52345678, 13456789, 12345, 67890),
  ('007', NULL, 'TC007', 52345710, 13456830, 22310, 71255);


-- insert traffic detector observations
INSERT INTO fairq_features.traffic_det_observations
SELECT
    mq_name,
    toTimeZone(toUTCTimestamp(tag + toIntervalHour(stunde), 'Europe/Berlin'), 'Europe/Berlin') + toIntervalHour(1) AS date_time,
    x,
    y,
    q_kfz_mq_hr,
    v_kfz_mq_hr,
    q_pkw_mq_hr,
    v_pkw_mq_hr,
    q_lkw_mq_hr,
    v_lkw_mq_hr
FROM fairq_raw.traffic_det_observations AS tdo
INNER JOIN fairq_raw.traffic_det_cross_sections_processed AS tdcsp ON tdo.mq_name = tdcsp.mq_short_name
INNER JOIN fairq_features.mapping_reprojection AS mr ON (tdcsp.lat_int = mr.lat_int) AND (tdcsp.lon_int = mr.lon_int)
WHERE multiIf((tdo.data_source = 0) AND (tdo.corr_hist IS NULL),
 true,
 tdo.corr_hist > 0.4);

-- insert traffic thermicam observations
INSERT INTO fairq_features.traffic_thermicam_observations (mq_name, date_time, x, y, q_kfz_mq_hr, v_kfz_mq_hr, q_pkw_mq_hr, v_pkw_mq_hr, q_lkw_mq_hr, v_lkw_mq_hr)
SELECT
    coalesce(nullIf(max(tmtc.mq_name), ''), cameraId) AS mq_name,
    toStartOfHour(toTimeZone(utc, 'Europe/Berlin')) AS date_time,
    tmtc.x as x,
    tmtc.y as y,
    sum(q_kfz_raw) AS q_kfz_mq_hr,
    sum(q_kfz_raw * v_kfz_raw) / nullIf(sum(q_kfz_raw), 0) AS v_kfz_mq_hr,
    sum(q_pkw_raw) AS q_pkw_mq_hr,
    sum(q_pkw_raw * v_pkw_raw) / nullIf(sum(q_pkw_raw), 0) AS v_pkw_mq_hr, 
    sum(q_lkw_raw) AS q_lkw_mq_hr,
    sum(q_lkw_raw * v_lkw_raw) / nullIf(sum(q_lkw_raw), 0) AS v_lkw_mq_hr
FROM
(
 SELECT
        cameraId,
        utc,

        -- pkw
        (qCar + qMotorbike + qVan) AS q_pkw_raw,
            (
                (if(vCar >= 0, qCar * vCar, 0)) +
                (if(vMotorbike >= 0, qMotorbike * vMotorbike, 0)) +
                (if(vVan >= 0, qVan * vVan, 0))
            )
            /
            nullIf(
                (if(vCar >= 0, qCar, 0) +
                 if(vMotorbike >= 0, qMotorbike, 0) +
                 if(vVan >= 0, qVan, 0)),
                0
            ) AS v_pkw_raw,

        -- lkw
        (qSmallTruck + qBus + qLargeTruck) AS q_lkw_raw,
            (
                (if(vSmallTruck >= 0, qSmallTruck * vSmallTruck, 0)) +
                (if(vBus >= 0, qBus * vBus, 0)) +
                (if(vLargeTruck >= 0, qLargeTruck * vLargeTruck, 0))
            )
            /
            nullIf(
                (if(vSmallTruck >= 0, qSmallTruck, 0) +
                 if(vBus >= 0, qBus, 0) +
                 if(vLargeTruck >= 0, qLargeTruck, 0)),
                0
            ) AS v_lkw_raw,

        -- kfz
        (
            qCar + qMotorbike + qVan +
            qSmallTruck + qBus + qLargeTruck
        ) AS q_kfz_raw,
            (
                (if(vCar >= 0, qCar * vCar, 0)) +
                (if(vMotorbike >= 0, qMotorbike * vMotorbike, 0)) +
                (if(vVan >= 0, qVan * vVan, 0)) +
                (if(vSmallTruck >= 0, qSmallTruck * vSmallTruck, 0)) +
                (if(vBus >= 0, qBus * vBus, 0)) +
                (if(vLargeTruck >= 0, qLargeTruck * vLargeTruck, 0))
            )
            /
            nullIf(
                (if(vCar >= 0, qCar, 0) +
                 if(vMotorbike >= 0, qMotorbike, 0) +
                 if(vVan >= 0, qVan, 0) +
                 if(vSmallTruck >= 0, qSmallTruck, 0) +
                 if(vBus >= 0, qBus, 0) +
                 if(vLargeTruck >= 0, qLargeTruck, 0)),
                0
            ) AS v_kfz_raw
    FROM fairq_raw.traffic_thermicam_observations
) tto 
LEFT JOIN fairq_features.traffic_mapping_teu_cam tmtc ON tmtc.cameraId = tto.cameraId
GROUP BY
    cameraId,
    date_time, 
    x,
    y;