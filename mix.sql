-- One experiment per connection. A segment must be known before assignment.
-- Each arm keeps its own denominator, even when the traffic split is uneven.
WITH cells AS (
    SELECT segment, arm, COUNT(*) AS n,
           SUM(closed - reopened) AS durable,
           SUM(reopened) AS reopens,
           SUM(cost_fen) AS fen
    FROM exposures
    GROUP BY segment, arm
),
totals AS (
    SELECT arm, SUM(n) AS population FROM cells GROUP BY arm
),
rates AS (
    SELECT c.*, 1.0 * n / t.population AS share,
           1000.0 * durable / n AS resolved_k,
           1000.0 * reopens / n AS reopened_k,
           10.0 * fen / n AS cny_k
    FROM cells AS c JOIN totals AS t ON t.arm = c.arm
),
segments AS (SELECT DISTINCT segment FROM cells),
pairs AS (
    -- Start from both arms' union. An inner join would silently drop gaps.
    SELECT s.segment,
           COALESCE(a.n, 0) AS a_n, COALESCE(b.n, 0) AS b_n,
           a.durable AS a_durable, b.durable AS b_durable,
           a.reopens AS a_reopens, b.reopens AS b_reopens,
           a.fen AS a_fen, b.fen AS b_fen,
           COALESCE(a.share, 0.0) AS share_a, COALESCE(b.share, 0.0) AS share_b,
           a.resolved_k AS ra, b.resolved_k AS rb,
           a.reopened_k AS oa, b.reopened_k AS ob,
           a.cny_k AS ca, b.cny_k AS cb
    FROM segments AS s
    LEFT JOIN rates AS a ON a.segment = s.segment AND a.arm = 'A'
    LEFT JOIN rates AS b ON b.segment = s.segment AND b.arm = 'B'
),
weights AS (
    SELECT *, (share_a + share_b) / 2.0 AS w FROM pairs
)
SELECT segment, a_n, b_n, a_durable, b_durable, a_reopens, b_reopens, a_fen, b_fen,
       share_a, share_b, w AS reference_share,
       w * (rb - ra) AS within_resolved,
       (share_b - share_a) * (ra + rb) / 2.0 AS mix_resolved,
       w * (ob - oa) AS within_reopened,
       w * (cb - ca) AS within_cny
FROM weights
ORDER BY segment COLLATE BINARY;
