-- insert traffic detector observations
INSERT INTO traffic_det_observations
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
INNER JOIN mapping_reprojection AS mr ON (tdcsp.lat_int = mr.lat_int) AND (tdcsp.lon_int = mr.lon_int)
WHERE multiIf((tdo.data_source = 0) AND (tdo.corr_hist IS NULL),
 true,
 tdo.corr_hist > 0.4)
AND date_time > now() - interval 7 days;

-- insert traffic thermicam observations
INSERT INTO traffic_thermicam_observations (mq_name, date_time, x, y, q_kfz_mq_hr, v_kfz_mq_hr, q_pkw_mq_hr, v_pkw_mq_hr, q_lkw_mq_hr, v_lkw_mq_hr)
SELECT
    coalesce(nullIf(max(tmtc.TEU), ''), cameraId) AS mq_name,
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
    where utc > now() - interval 7 days
    and (toStartOfHour(utc), cameraId) in (
        select distinct toStartOfHour(utc) as date_time, cameraId
        from fairq_raw.traffic_thermicam_observations
        group by date_time, cameraId, zoneName
        having count(*) >= 11 -- at least 11 out of 12 values to avoid inserting too many incomplete observations
    )
) tto 
LEFT JOIN traffic_mapping_teu_cam tmtc ON tto.cameraId = tmtc.WBK
GROUP BY
    cameraId,
    date_time, 
    x,
    y;