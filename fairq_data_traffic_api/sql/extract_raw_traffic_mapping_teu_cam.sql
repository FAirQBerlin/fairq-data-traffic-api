SELECT
  arrayJoin(splitByChar('/', TEU)) AS TEU,
  WBK,
  longitude,
  latitude
FROM fairq_raw.traffic_mapping_teu_cam;