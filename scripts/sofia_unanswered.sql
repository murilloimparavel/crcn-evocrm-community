-- Run via psql -X -qAt. Client overrides are quoted as values, never identifiers.
\set ON_ERROR_STOP on
\if :{?sla_minutes}
\else
  \set sla_minutes 10
\endif
\if :{?lookback_days}
\else
  \set lookback_days 45
\endif
BEGIN READ ONLY;
SET LOCAL statement_timeout = '10s';
SET LOCAL TIME ZONE 'UTC';
WITH incoming AS (
  SELECT m.id, m.conversation_id, m.created_at,
         bool_or(d.skipped_reason LIKE 'turn_quarantined:%') AS blocked,
         bool_or(d.skipped_reason LIKE 'history_synced:conversation_gate:%') AS gated,
         bool_or(d.delivered_at IS NOT NULL) AS accepted
  FROM messages m
  LEFT JOIN bot_runtime_deliveries d ON d.message_id = m.id
  WHERE m.created_at BETWEEN now() - make_interval(days => :'lookback_days'::int) AND now()
    AND m.source = 0 AND NOT m.private AND m.message_type = 0 AND m.sender_type = 'Contact'
    AND EXISTS (SELECT 1 FROM agent_bot_inboxes b WHERE b.inbox_id = m.inbox_id AND b.status = 0)
  GROUP BY m.id
), outstanding AS (
  SELECT i.* FROM incoming i
  WHERE NOT EXISTS (
    SELECT 1 FROM messages o WHERE o.conversation_id = i.conversation_id
      AND o.created_at > i.created_at AND o.created_at <= now()
      AND o.source = 0 AND NOT o.private AND o.message_type = 1
      AND o.status IN (1,2) AND o.followup_execution_id IS NULL
  )
), batches AS (
  SELECT conversation_id, min(created_at) AS since, max(created_at) AS latest, count(*) AS inputs,
         bool_or(blocked) AS blocked, bool_or(gated) AS gated, bool_or(accepted) AS accepted
  FROM outstanding GROUP BY conversation_id
), snapshot AS (
  SELECT c.display_id, c.status, c.assignee_id, c.team_id, b.*, o.status AS outbound,
         regexp_split_to_array(coalesce(c.cached_label_list,''), '\s*,\s*') AS labels
  FROM batches b JOIN conversations c ON c.id = b.conversation_id
  LEFT JOIN LATERAL (
    SELECT m.status FROM messages m WHERE m.conversation_id = c.id
      AND m.created_at > b.latest AND m.created_at <= now()
      AND m.source = 0 AND NOT m.private AND m.message_type = 1
      AND m.followup_execution_id IS NULL
    ORDER BY m.created_at DESC, m.id LIMIT 1
  ) o ON true
)
SELECT json_build_object(
  'conversation', display_id, 'inputs', inputs,
  'age_minutes', floor(extract(epoch FROM (now() - since))/60),
  'owner', CASE WHEN status = 1 THEN 'resolved' WHEN status = 3 THEN 'snoozed'
                WHEN status = 0 OR 'crcn_humano_atendendo' = ANY(labels) THEN 'human'
                ELSE 'pending' END,
  'bucket', CASE WHEN status IN (1,3) THEN 'history' ELSE 'active' END,
  'conflict', labels @> ARRAY['crcn_humano_atendendo','crcn_ia_conversando'],
  'unassigned', status = 0 AND assignee_id IS NULL AND team_id IS NULL,
  'quarantined', coalesce(blocked,false),
  'signal', CASE WHEN outbound = 3 THEN 'send_failed' WHEN outbound = 0 THEN 'sent_unconfirmed'
                 WHEN blocked THEN 'quarantined' WHEN gated THEN 'history_only'
                 WHEN accepted THEN 'runtime_only' ELSE 'no_delivery' END)
FROM snapshot
WHERE since <= now() - make_interval(mins => :'sla_minutes'::int)
   OR blocked OR outbound = 3
   OR (status = 0 AND assignee_id IS NULL AND team_id IS NULL)
   OR (status IN (0,2) AND labels @> ARRAY['crcn_humano_atendendo','crcn_ia_conversando'])
ORDER BY since, display_id;
ROLLBACK;
