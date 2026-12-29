-- 가장 큰 행과 그 필드의 버전별 크기. 읽기 전용, 내용은 읽지 않음, thread_id 는 해시 8자리만.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '500ms';
SET LOCAL max_parallel_workers_per_gather = 0;

-- A) 큰 행 20개
SELECT 'checkpoint_blobs' AS "table", channel, split_part(checkpoint_ns, ':', 1) AS ns,
       split_part(version, '.', 1)::int AS step, left(md5(thread_id), 8) AS thread_hash,
       octet_length(blob) AS bytes, pg_size_pretty(octet_length(blob)::bigint) AS size,
       pg_size_pretty(pg_column_size(blob)::bigint) AS on_disk
FROM checkpoint_blobs WHERE blob IS NOT NULL
ORDER BY octet_length(blob) DESC LIMIT 20;

SELECT 'checkpoint_writes' AS "table", channel, split_part(checkpoint_ns, ':', 1) AS ns,
       left(md5(thread_id), 8) AS thread_hash,
       octet_length(blob) AS bytes, pg_size_pretty(octet_length(blob)::bigint) AS size,
       pg_size_pretty(pg_column_size(blob)::bigint) AS on_disk
FROM checkpoint_writes
ORDER BY octet_length(blob) DESC LIMIT 20;

-- B) 가장 큰 행이 나온 대화에서 그 필드가 단계마다 얼마나 커졌나
WITH top AS (SELECT thread_id, checkpoint_ns, channel FROM checkpoint_blobs
             WHERE blob IS NOT NULL ORDER BY octet_length(blob) DESC LIMIT 1),
v AS (SELECT b.channel, split_part(b.version, '.', 1)::int AS step, octet_length(b.blob) AS bytes
      FROM checkpoint_blobs b JOIN top USING (thread_id, checkpoint_ns, channel))
SELECT channel, step, bytes, pg_size_pretty(bytes::bigint) AS size,
       round(bytes::numeric / nullif(lag(bytes) OVER (ORDER BY step), 0), 2) AS times_prev
FROM v ORDER BY step;
COMMIT;
