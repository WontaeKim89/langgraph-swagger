-- 읽기 전용. 통계와 표본만 읽는다. 내용(blob)과 thread_id 값은 결과에 나오지 않는다.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '5s';
SET LOCAL lock_timeout = '500ms';
SET LOCAL max_parallel_workers_per_gather = 0;

-- 1) 테이블 크기와 죽은 행 (카탈로그만 읽음)
SELECT c.relname AS "table", c.reltuples::bigint AS est_rows,
       pg_relation_size(c.oid) AS heap_bytes,
       coalesce(pg_relation_size(nullif(c.reltoastrelid, 0)), 0) AS toast_bytes,
       pg_indexes_size(c.oid) AS index_bytes,
       s.n_live_tup, s.n_dead_tup, ts.n_dead_tup AS toast_dead,
       s.n_tup_ins, s.n_tup_del,
       greatest(s.last_autovacuum, s.last_vacuum)::timestamp(0) AS last_vacuum,
       greatest(ts.last_autovacuum, ts.last_vacuum)::timestamp(0) AS last_toast_vacuum
FROM pg_class c
JOIN pg_stat_all_tables s ON s.relid = c.oid
LEFT JOIN pg_stat_all_tables ts ON ts.relid = c.reltoastrelid
WHERE c.oid IN (to_regclass('checkpoints'), to_regclass('checkpoint_blobs'),
                to_regclass('checkpoint_writes'));

-- 2) 필드(channel)별 비중. 표본 최대 2,000 페이지(약 16MB)
SELECT 'checkpoint_blobs' AS "table", channel,
       split_part(checkpoint_ns, ':', 1) AS ns,
       count(*) AS sample_rows, sum(octet_length(blob)) AS raw_bytes,
       sum(pg_column_size(blob)) AS stored_bytes, max(octet_length(blob)) AS max_bytes
FROM checkpoint_blobs TABLESAMPLE SYSTEM ((SELECT least(100, 100.0 * 2000 /
       greatest(relpages, 1)) FROM pg_class WHERE oid = to_regclass('checkpoint_blobs')))
GROUP BY 2, 3 ORDER BY stored_bytes DESC NULLS LAST LIMIT 40;

SELECT 'checkpoint_writes' AS "table", channel,
       split_part(checkpoint_ns, ':', 1) AS ns,
       count(*) AS sample_rows, sum(octet_length(blob)) AS raw_bytes,
       sum(pg_column_size(blob)) AS stored_bytes, max(octet_length(blob)) AS max_bytes
FROM checkpoint_writes TABLESAMPLE SYSTEM ((SELECT least(100, 100.0 * 2000 /
       greatest(relpages, 1)) FROM pg_class WHERE oid = to_regclass('checkpoint_writes')))
GROUP BY 2, 3 ORDER BY stored_bytes DESC NULLS LAST LIMIT 40;

-- 3) 언제 만든 체크포인트가 남아 있나. checkpoint_id(uuid6)에 든 시각만 푼다
SELECT date_trunc('week', to_timestamp((('x' || lpad(substr(checkpoint_id, 1, 8) ||
         substr(checkpoint_id, 10, 4) || substr(checkpoint_id, 16, 3), 16, '0'))::bit(64)::bigint
         - 122192928000000000) / 1e7))::date AS week,
       count(*) AS sample_rows, count(DISTINCT thread_id) AS sample_threads
FROM checkpoints TABLESAMPLE SYSTEM ((SELECT least(100, 100.0 * 2000 /
       greatest(relpages, 1)) FROM pg_class WHERE oid = to_regclass('checkpoints')))
GROUP BY 1 ORDER BY 1;
COMMIT;
