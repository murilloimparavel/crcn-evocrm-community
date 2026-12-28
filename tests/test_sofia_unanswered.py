"""Integration tests use temp tables in one PostgreSQL session. No permanent writes."""
import json
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SQL = (ROOT / 'scripts/sofia_unanswered.sql').read_text()


@unittest.skipUnless(os.environ.get('SOFIA_TEST_SOCKET', '').startswith('/'), 'local socket required')
class UnansweredTest(unittest.TestCase):
    def test_synthetic_history(self):
        fixture = """
        SET TIME ZONE 'UTC';
        CREATE TEMP TABLE conversations(id int,display_id int,status int,cached_label_list text,
          assignee_id int,team_id int);
        CREATE TEMP TABLE agent_bot_inboxes(inbox_id int,status int);
        CREATE TEMP TABLE messages(id int primary key,conversation_id int,inbox_id int,
          created_at timestamp,source int,private boolean,message_type int,sender_type text,
          status int,followup_execution_id int);
        CREATE TEMP TABLE bot_runtime_deliveries(message_id int,skipped_reason text,delivered_at timestamp);
        INSERT INTO agent_bot_inboxes VALUES (1,0),(2,1);
        INSERT INTO conversations SELECT i,i,2,'',100,200 FROM generate_series(1,22) i;
        UPDATE conversations SET status=0,cached_label_list='crcn_ia_conversando, crcn_humano_atendendo' WHERE id=2;
        UPDATE conversations SET assignee_id=NULL WHERE id=3;
        UPDATE conversations SET cached_label_list='crcn_ia_conversando, crcn_humano_atendendo' WHERE id=5;
        UPDATE conversations SET status=1 WHERE id=17;
        UPDATE conversations SET status=3 WHERE id=18;
        UPDATE conversations SET status=0,assignee_id=NULL,team_id=NULL WHERE id=19;
        INSERT INTO messages SELECT i,i,1,now()-interval '30 minutes',0,false,0,'Contact',0,NULL
          FROM generate_series(1,16) i;
        UPDATE messages SET created_at=now()-interval '1 minute' WHERE id IN (3,4,5);
        UPDATE messages SET source=1 WHERE id=6;
        UPDATE messages SET inbox_id=2 WHERE id=7;
        UPDATE messages SET created_at=now()-interval '46 days' WHERE id=16;
        INSERT INTO messages SELECT 100+i,i,1,now()-interval '10 seconds',0,false,1,'AgentBot',1,NULL
          FROM unnest(ARRAY[4,8,9,10,11,12,13,14]) i;
        UPDATE messages SET status=3 WHERE id=104;
        UPDATE messages SET status=2,sender_type='User' WHERE id=109;
        UPDATE messages SET private=true WHERE id=110;
        UPDATE messages SET source=1 WHERE id=111;
        UPDATE messages SET followup_execution_id=1 WHERE id=112;
        UPDATE messages SET status=0 WHERE id=113;
        UPDATE messages SET created_at=now()-interval '35 minutes' WHERE id=114;
        INSERT INTO messages VALUES (30,1,1,now()-interval '1 minute',0,false,0,'Contact',0,NULL);
        INSERT INTO messages VALUES (31,17,1,now()-interval '30 minutes',0,false,0,'Contact',0,NULL),
          (32,18,1,now()-interval '30 minutes',0,false,0,'Contact',0,NULL),
          (33,19,1,now()-interval '30 minutes',0,false,0,'Contact',0,NULL),
          (132,18,1,now()-interval '10 seconds',0,false,1,'AgentBot',3,NULL);
        UPDATE conversations SET assignee_id=NULL,team_id=NULL WHERE id=20;
        UPDATE conversations SET status=0,team_id=NULL WHERE id=21;
        UPDATE conversations SET status=0,assignee_id=NULL WHERE id=22;
        INSERT INTO messages SELECT 50+i,i,1,now()-interval '1 minute',0,false,0,'Contact',0,NULL
          FROM generate_series(20,22) i;
        ALTER TABLE messages ADD COLUMN content text;
        INSERT INTO conversations SELECT i,i,2,'',NULL,NULL FROM generate_series(23,29) i;
        UPDATE conversations SET status=0 WHERE id=23;
        UPDATE conversations SET cached_label_list='crcn_humano_atendendo' WHERE id=24;
        UPDATE conversations SET team_id=200 WHERE id=26;
        UPDATE conversations SET status=1 WHERE id=27;
        INSERT INTO messages SELECT i+100,i,1,
          CASE WHEN i=23 THEN now()-interval '12 minutes' ELSE now()-interval '2 minutes' END,
          0,false,0,'Contact',0,NULL,NULL
          FROM generate_series(23,29) i;
        INSERT INTO messages SELECT i+200,i,1,
          CASE WHEN i=23 THEN now()-interval '11 minutes' ELSE now()-interval '1 minute' END,
          0,false,1,'AgentBot',1,NULL,
          CASE WHEN i IN (23,24) THEN 'Recebido' WHEN i=29 THEN 'Não consegui encaminhar agora'
          ELSE 'Preciso que a equipe confira o pagamento' END FROM generate_series(23,29) i;
        INSERT INTO messages VALUES (401,25,1,now()-interval '45 seconds',0,false,0,'Contact',0,NULL,'Retorno?'),
          (402,25,1,now()-interval '30 seconds',0,false,1,'AgentBot',1,NULL,'Não posso agendar.');
        INSERT INTO messages VALUES (400,28,1,now()-interval '20 seconds',0,false,1,'User',1,NULL,'Conferido');
        INSERT INTO bot_runtime_deliveries VALUES (1,'turn_quarantined:legacy_pending',NULL),
          (2,'history_synced:conversation_gate:status',NULL),(3,'turn_quarantined:turn_quarantined',NULL),
          (15,NULL,now());
        ALTER TABLE conversations ADD COLUMN additional_attributes jsonb;
        UPDATE conversations SET additional_attributes = jsonb_build_object(
          'sofia_queue_since', floor(extract(epoch FROM now()-interval '12 minutes'))::bigint)
          WHERE id=23;
        INSERT INTO conversations VALUES (30,30,0,'crcn_humano_atendendo',NULL,NULL,
          jsonb_build_object('sofia_queue_since',floor(extract(epoch FROM now()-interval '1 minute'))::bigint));
        INSERT INTO conversations VALUES (31,31,2,'crcn_ia_conversando',4,5,NULL);
        INSERT INTO messages VALUES
          (501,31,1,now()-interval '6 minutes',0,false,0,'Contact',0,NULL,'Quero atendente'),
          (502,31,1,now()-interval '5 minutes',0,false,1,'AgentBot',1,NULL,'Não consegui concluir o encaminhamento'),
          (503,31,1,now()-interval '4 minutes',0,false,0,'Contact',0,NULL,'Fico aguardando'),
          (504,31,1,now()-interval '3 minutes',0,false,1,'AgentBot',1,NULL,'Aguarde');
        INSERT INTO messages VALUES (500,30,1,now()-interval '2 days',0,false,0,'Contact',0,NULL,NULL);
        """
        result = subprocess.run(['psql','-XqAtw','-v','ON_ERROR_STOP=1','-h',os.environ['SOFIA_TEST_SOCKET'],
                                 '-U','postgres','-d','postgres'],input=fixture+SQL, text=True,
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = {row['conversation']:row for row in map(json.loads,result.stdout.splitlines())}
        self.assertEqual(set(rows), {1,2,3,4,5,10,11,12,13,14,15,17,18,19,23,24,25,29,31})
        self.assertFalse(rows[31]["unassigned"])
        self.assertEqual(rows[31]["signal"], "handoff_missing")
        for key in (23,24,25,29):
            self.assertTrue(rows[key]['unassigned'])
            self.assertEqual(rows[key]['inputs'], 0)
        self.assertEqual(rows[25]['signal'], 'handoff_missing')
        self.assertEqual(rows[29]['signal'], 'handoff_missing')
        self.assertEqual(rows[23]['signal'], 'queue_overdue')
        self.assertTrue(rows[23]['queue_overdue'])
        monitor = (ROOT / 'scripts/monitoring/sofia_monitor.sql').read_text()
        result = subprocess.run(['psql', '-XqAtw', '-h', os.environ['SOFIA_TEST_SOCKET'],
                                 '-U', 'postgres', '-d', 'postgres'], input=fixture+monitor,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('active|queue_overdue|2', result.stdout.splitlines())
        self.assertIn('active|unassigned|1', result.stdout.splitlines())
        self.assertIn('active|handoff_missing|3', result.stdout.splitlines())
        self.assertEqual(rows[1]['inputs'],2)
        self.assertEqual(rows[1]['signal'],'quarantined')
        self.assertTrue(rows[2]['conflict'])
        self.assertEqual(rows[2]['owner'],'human')
        self.assertEqual(rows[2]['signal'],'history_only')
        self.assertEqual(rows[4]['signal'],'send_failed')
        self.assertEqual(rows[13]['signal'],'sent_unconfirmed')
        self.assertEqual(rows[15]['signal'],'runtime_only')
        self.assertEqual(rows[3]['bucket'],'active')
        self.assertFalse(rows[3]['unassigned'])
        self.assertEqual(rows[5]['bucket'],'active')
        self.assertTrue(rows[5]['conflict'])
        self.assertEqual(rows[17]['bucket'],'history')
        self.assertEqual(rows[18]['bucket'],'history')
        self.assertEqual(rows[19]['owner'],'human')
        self.assertTrue(rows[19]['unassigned'])


class MonitorCLI(unittest.TestCase):
    def check(self, stdout, expected):
        import contextlib
        import io
        import importlib.util
        from unittest.mock import patch

        spec = importlib.util.spec_from_file_location('monitor', ROOT / 'scripts/sofia_unanswered.py')
        monitor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(monitor)
        with patch('sys.argv', ['monitor']), patch.object(monitor.subprocess, 'run') as run:
            run.return_value.stdout = stdout
            output, errors = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                self.assertEqual(monitor.main(), expected)
            self.assertNotIn('sensitive', output.getvalue() + errors.getvalue())
            if expected != 2:
                self.assertEqual(json.loads(output.getvalue())['alerts'], expected)

    def test_fail_closed(self):
        self.check('sensitive invalid result', 2)

    def test_alert(self):
        self.check('{"conversation":1,"signal":"send_failed"}\n', 1)

    def test_history_is_not_counted_as_alert(self):
        self.check('{"conversation":1,"bucket":"history"}\n', 0)

    def test_clear(self):
        self.check('', 0)
