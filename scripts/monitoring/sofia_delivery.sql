BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL TIME ZONE 'UTC';
WITH incoming AS (
  SELECT m.conversation_id, max(m.created_at) AS last_in
  FROM messages m JOIN bot_runtime_deliveries d ON d.message_id=m.id
  JOIN agent_bots b ON b.id=d.agent_bot_id AND b.name='sofia_orquestradora_crcn'
  WHERE m.created_at >= greatest(timestamp '2026-12-29 22:10:43', now() at time zone 'UTC' - interval '30 minutes')
    AND m.message_type=0 AND m.sender_type='Contact' AND NOT m.private AND d.delivered_at IS NOT NULL
  GROUP BY m.conversation_id
), outcome AS (
  SELECT CASE WHEN reply.status=3 THEN 'failed'
              WHEN reply.status=2 THEN 'read'
              WHEN reply.status=1 THEN 'delivered'
              WHEN reply.status=0 THEN 'sent'
              WHEN c.status<>2 OR coalesce(c.cached_label_list,'') LIKE '%crcn_humano_atendendo%' THEN 'left_bot'
              WHEN last_in < (now() at time zone 'UTC') - interval '5 minutes' THEN 'waiting_over_5m'
              ELSE 'waiting' END AS result
    FROM incoming i JOIN conversations c ON c.id=i.conversation_id
    LEFT JOIN LATERAL (
      SELECT o.status FROM messages o JOIN agent_bots b ON o.sender_id=b.id
      WHERE o.conversation_id=i.conversation_id AND o.sender_type='AgentBot' AND o.message_type=1
        AND b.name='sofia_orquestradora_crcn' AND NOT o.private AND o.created_at>i.last_in AND o.followup_execution_id IS NULL
      ORDER BY o.created_at LIMIT 1
    ) reply ON true
)
SELECT result,count(*) FROM outcome GROUP BY result;
COMMIT;
