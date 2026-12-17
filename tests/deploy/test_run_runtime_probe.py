import ast
import importlib.util
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.error
import urllib.request
from unittest.mock import patch, Mock

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/run-runtime-probe.py'
spec = importlib.util.spec_from_file_location('run_runtime_probe', path)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
runtime_spec = importlib.util.spec_from_file_location('runtime_staging_probe', path.parent / 'runtime-staging-probe.py')
runtime = importlib.util.module_from_spec(runtime_spec)
runtime_spec.loader.exec_module(runtime)


class ProcessorLookup(unittest.TestCase):
    def test_resolves_only_running_processor_from_staging_project(self):
        with patch.object(probe.subprocess, 'check_output', return_value='abc123abc123\n') as query:
            self.assertEqual(probe.processor_container(), 'abc123abc123')
        arguments = query.call_args.args[0]
        self.assertIn('label=com.docker.compose.project=' + probe.RESOURCE, arguments)
        self.assertIn('label=com.docker.compose.service=evocrm_processor', arguments)
        self.assertIn('label=com.docker.compose.oneoff=False', arguments)

    def test_rejects_missing_multiple_or_invalid_results(self):
        for output in ('', 'abc123abc123\ndef456def456\n', '--all\n'):
            with self.subTest(output=output), patch.object(probe.subprocess, 'check_output', return_value=output):
                with self.assertRaises(RuntimeError):
                    probe.processor_container()

    def test_private_log_redacts_secret_even_when_file_already_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'metadata.json').write_text(json.dumps({'service_uuid': probe.RESOURCE}))
            (root / 'synthetic-secrets.private.json').write_text(json.dumps({'bot': 'synthetic-secret'}))
            (root / 'runtime-staging-probe.py').write_text('pass')
            log = root / 'runtime-probe.private.log'
            log.write_text('old')
            log.chmod(0o644)
            result = Mock(returncode=1, stdout='', stderr='error synthetic-secret')
            with patch.object(probe, 'ROOT', root), patch.object(probe, 'processor_container', return_value='abc123abc123'), \
                 patch.object(probe, 'verify_network'), \
                 patch.object(probe.subprocess, 'run', return_value=result):
                with self.assertRaises(RuntimeError):
                    probe.main()
            self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
            self.assertEqual(log.read_text(), 'error [REDACTED]')

    def test_failed_run_removes_previous_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt = root / 'runtime-probe-result.json'
            receipt.write_text('old success')
            (root / 'metadata.json').write_text(json.dumps({'service_uuid': 'wrong'}))
            with patch.object(probe, 'ROOT', root), self.assertRaises(RuntimeError):
                probe.main()
            self.assertFalse(receipt.exists())

    def test_alarm_terminates_exec_process(self):
        wrapper = probe.EXEC_WRAPPER.replace(f'signal.alarm({probe.PROBE_SECONDS})', 'signal.alarm(1)')
        result = subprocess.run([sys.executable, '-c', wrapper],
                                input='import time; time.sleep(10)', text=True, timeout=5)
        self.assertLess(result.returncode, 0)
        self.assertLess(probe.PROBE_SECONDS, probe.CLIENT_SECONDS)

    def test_timeout_hierarchy_covers_probe_and_docker_lookups(self):
        # Five requests, a reply wait, and the full dedup observation window.
        self.assertGreater(probe.PROBE_SECONDS, 5 * 10 + 75 + runtime.DEDUP_OBSERVATION_SECONDS)
        self.assertGreater(runtime.DEDUP_OBSERVATION_SECONDS, runtime.DEBOUNCE_SECONDS)
        cycle = (path.parent / 'staging-cycle.py').read_text()
        calls = [node for node in ast.walk(ast.parse(cycle))
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                 and node.func.id == 'command' and node.args
                 and 'run-runtime-probe.py' in ast.unparse(node.args[0])]
        self.assertEqual(len(calls), 1)
        # Four Docker lookups can each consume 15 seconds before exec.
        self.assertGreater(ast.literal_eval(calls[0].args[2]), probe.CLIENT_SECONDS + 4 * 15)

    def test_secret_is_never_forwarded_on_redirect(self):
        received = []

        class RedirectHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                received.append(self.path)
                self.send_response(302 if self.path == '/redirect' else 200)
                if self.path == '/redirect':
                    self.send_header('Location', '/target')
                self.end_headers()

        with HTTPServer(('127.0.0.1', 0), RedirectHandler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                request = urllib.request.Request(
                    f'http://127.0.0.1:{server.server_port}/redirect',
                    headers={'X-Bot-Runtime-Secret': 'synthetic-secret'})
                with self.assertRaises(urllib.error.HTTPError) as error:
                    runtime.make_opener().open(request, timeout=5)
                self.assertEqual(error.exception.code, 302)
                self.assertEqual(received, ['/redirect'])
            finally:
                server.shutdown()
                thread.join()

    def test_network_requires_internal_and_exclusive_staging_endpoints(self):
        processor, runtime, foreign = ('a' * 64, 'b' * 64, 'c' * 64)
        network_id = 'd' * 64

        def container(identifier, service, project=probe.RESOURCE, extra=False):
            networks = {probe.RESOURCE: {'NetworkID': network_id, 'Aliases': [service]}}
            if extra:
                networks['other'] = {'NetworkID': 'e' * 64}
            return {'Id': identifier, 'State': {'Running': True},
                    'Config': {'Labels': {'com.docker.compose.project': project,
                                          'com.docker.compose.service': service}},
                    'NetworkSettings': {'Networks': networks}}

        valid = [container(processor, 'evocrm_processor'), container(runtime, 'evocrm_bot_runtime')]
        collision = container(foreign, 'other')
        collision['NetworkSettings']['Networks'][probe.RESOURCE]['DNSNames'] = ['EVOCRM_BOT_RUNTIME.']
        for internal, containers, allowed in [
            (True, valid, True),
            (False, valid, False),
            (True, [*valid, container(foreign, 'foreign', 'production')], False),
            (True, [container(processor, 'evocrm_processor', extra=True), valid[1]], False),
            (True, [*valid, collision], False),
        ]:
            network = {'Name': probe.RESOURCE, 'Internal': internal, 'Id': network_id,
                       'Containers': {item['Id']: {} for item in containers}}

            def output(args, **kwargs):
                if args[1] == 'ps':
                    return runtime[:12] if 'label=com.docker.compose.service=evocrm_bot_runtime' in args else processor[:12]
                if args[1] == 'network':
                    return json.dumps([network])
                return json.dumps(containers)

            with self.subTest(internal=internal, containers=len(containers), allowed=allowed), \
                 patch.object(probe.subprocess, 'check_output', side_effect=output):
                if allowed:
                    probe.verify_network(processor[:12])
                else:
                    with self.assertRaises(RuntimeError):
                        probe.verify_network(processor[:12])
