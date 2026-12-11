import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/staging-status.py'
spec = importlib.util.spec_from_file_location('staging_status', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class StagingStatus(unittest.TestCase):
    def setUp(self):
        self.active = {service: format(index + 1, '012x')
                       for index, service in enumerate(module.EXPECTED_SERVICES)}
        self.image_ids = {service: 'sha256:' + 'a' * 64 for service in module.EXPECTED_SERVICES}
        self.image_ids['evocrm_crm_sidekiq'] = self.image_ids['evocrm_crm']

    def inspect(self, container_id):
        service = next(name for name, value in self.active.items() if value == container_id)
        return {'Image': self.image_ids[service],
                'State': {'Running': True, 'Health': {'Status': 'healthy'}}}

    def test_idle_staging_is_expected_and_does_not_alert(self):
        self.assertEqual(module.status({}, self.inspect, lambda _: False),
                         {'resource': module.RESOURCE, 'state': 'idle', 'healthy': True})

    def test_monitor_suppresses_transitional_state_while_cycle_lock_is_held(self):
        result = module.status({}, self.inspect, lambda _: False, cycle_in_progress=True)
        self.assertEqual(result['state'], 'cycle-in-progress')
        self.assertTrue(result['healthy'])

    def test_active_stack_uses_all_fixed_services_and_worker_heartbeat(self):
        seen = []
        result = module.status(self.active, self.inspect, lambda cid: seen.append(cid) or True)
        self.assertTrue(result['healthy'])
        self.assertEqual(result['state'], 'active')
        self.assertEqual(seen, [self.active['evocrm_crm_sidekiq']])

    def test_active_services_reads_only_fixed_project_labels(self):
        output = '\n'.join(container + ' ' + service
                            for service, container in self.active.items()) + '\n'
        with patch.object(module.subprocess, 'check_output', return_value=output) as call:
            self.assertEqual(module.active_services(), self.active)
        self.assertIn('label=com.docker.compose.project=' + module.RESOURCE, call.call_args.args[0])

    def test_active_services_rejects_unrecognized_service_labels(self):
        with patch.object(module.subprocess, 'check_output', return_value='abcdef012345 unknown-service\n'):
            with self.assertRaisesRegex(ValueError, 'Unexpected'):
                module.active_services()

    def test_partial_stack_or_missing_worker_is_unhealthy(self):
        partial = dict(self.active)
        partial.pop('redis')
        self.assertFalse(module.status(partial, self.inspect, lambda _: True)['healthy'])
        self.assertFalse(module.status(self.active, self.inspect, lambda _: False)['healthy'])

    def test_divergent_crm_worker_image_is_unhealthy(self):
        self.image_ids['evocrm_crm_sidekiq'] = 'sha256:' + 'b' * 64
        result = module.status(self.active, self.inspect, lambda _: True)
        self.assertFalse(result['healthy'])


if __name__ == '__main__':
    unittest.main()
