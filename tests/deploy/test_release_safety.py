import datetime as dt
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('safety', Path(__file__).resolve().parents[2] / 'scripts/deploy/release-safety.py')
safety = importlib.util.module_from_spec(spec)
spec.loader.exec_module(safety)


class ReleaseSafety(unittest.TestCase):
    def test_local_archive(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(safety, 'ROOT', Path(tmp).resolve()):
            path = safety.ROOT / 'local-check' / 'file.dump'
            path.parent.mkdir()
            path.write_bytes(b'test')
            path.chmod(0o600)
            now = dt.datetime.now(dt.timezone.utc)
            proof = dict(started_at=now.isoformat(), archive=str(path), database='db', restored=True,
                         sha256=safety.checksum(path))
            safety.verify_local(proof, 'db', now)
            for change in (dict(database='other'), dict(restored=False), dict(sha256='bad'),
                           dict(started_at=(now - dt.timedelta(hours=25)).isoformat()),
                           dict(started_at=(now + dt.timedelta(minutes=1)).isoformat())):
                with self.assertRaises(ValueError):
                    safety.verify_local({**proof, **change}, 'db', now)
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                safety.verify_local(proof, 'db', now)

    def test_auth_pair(self):
        doc = {'services': {name: dict(image=safety.REF) for name in safety.AUTH}}
        def inspect(name):
            return dict(Config=dict(Image=safety.REF), Image=safety.DIGEST,
                        State=dict(Running=True, Health=dict(Status='healthy')))
        safety.verify_auth(doc, inspect, 'test')
        with self.assertRaises(ValueError):
            safety.verify_auth(doc, inspect, 'test', previous=True)
        doc['services'][safety.AUTH[1]]['image'] = safety.PREVIOUS
        with self.assertRaises(ValueError):
            safety.verify_auth(doc, inspect, 'test')

    def test_profile_requires_exact_401(self):
        url = 'https://crm.caldasindica.com/api/v1/profile'
        with patch.object(safety.urllib.request, 'urlopen') as fetch:
            with self.assertRaises(ValueError):
                safety.check_anonymous_profile()
            req = fetch.call_args.args[0]
            self.assertEqual(req.full_url, url)
            self.assertEqual(req.get_header('User-agent'), 'EvoCRM-Healthcheck/1.0')
            for code, target in [(403, url), (502, url), (401, url + '/other')]:
                fetch.side_effect = safety.urllib.error.HTTPError(target, code, '', {}, None)
                with self.assertRaises(safety.urllib.error.HTTPError):
                    safety.check_anonymous_profile()
            fetch.side_effect = safety.urllib.error.HTTPError(url, 401, '', {}, None)
            safety.check_anonymous_profile()
