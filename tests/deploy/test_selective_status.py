import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/selective-status.py'
spec = importlib.util.spec_from_file_location('selective_status', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.data = {name: {'Image': 'sha256:' + ('a' if name != 'evocrm_frontend' else 'b') * 64,
                            'State': {'Running': True, 'Health': {'Status': 'healthy'}},
                            'Config': {'Image': 'latest'}} for name in module.SERVICES}

    def test_reports_active_image_ids_and_health(self):
        value = module.status(lambda name: self.data[name.removesuffix('-' + module.RESOURCE)])
        self.assertTrue(value['healthy'])
        self.assertEqual(value['services']['evocrm_frontend']['image_id'], 'sha256:' + 'b' * 64)

    def test_rejects_mismatched_worker_version(self):
        self.data['evocrm_crm_sidekiq']['Image'] = 'sha256:' + 'c' * 64
        with self.assertRaises(ValueError):
            module.status(lambda name: self.data[name.removesuffix('-' + module.RESOURCE)])

    def test_reports_unhealthy_container(self):
        self.data['evocrm_crm']['State']['Running'] = False
        value = module.status(lambda name: self.data[name.removesuffix('-' + module.RESOURCE)])
        self.assertFalse(value['healthy'])


if __name__ == '__main__':
    unittest.main()
