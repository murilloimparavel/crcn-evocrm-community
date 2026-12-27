import importlib.util
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts/deploy/verify_crm_capabilities.py'
SPEC = importlib.util.spec_from_file_location('verify_crm_capabilities', SCRIPT)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class VerifyCrmCapabilitiesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = Path(self.temp.name) / 'app'
        self.addCleanup(self.temp.cleanup)
        fixtures = {
            'controllers/api/v1/knowledge_entries_controller.rb':
                '  def update\n  end\n  def publish\n    target = find_active_base\n  end\n  def archive\n  end',
            'services/knowledge/graph_indexer.rb': 'class GraphIndexer',
            'services/knowledge_runtime/graph_retrieval.rb': 'class GraphRetrieval',
            'jobs/knowledge/graph_index_job.rb': 'class Knowledge::GraphIndexJob',
            'controllers/api/v1/conversations/assignments_controller.rb':
                "claim: 'conversations.update'\n  def claim",
            'services/evolution_hub/channel_connected_handler.rb':
                "meta['token_expires_at'] || ig_connection['token_expires_at']\n"
                "channel.expires_at = parsed_expires_at if parsed_expires_at",
            '../config/routes.rb': "post 'assignments/claim', to: 'conversations/assignments#claim'",
        }
        for name, content in fixtures.items():
            destination = self.app / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content)

    def test_accepts_complete_crm_capability_set(self):
        self.assertEqual(module.verify(self.app), [])

    def test_rejects_missing_graph_index_job(self):
        (self.app / 'jobs/knowledge/graph_index_job.rb').unlink()
        failures = module.verify(self.app)
        self.assertTrue(any('missing' in item and 'graph_index_job.rb' in item for item in failures))

    def test_rejects_removed_assignments_claim_action(self):
        path = self.app / 'controllers/api/v1/conversations/assignments_controller.rb'
        path.write_text(path.read_text().replace('def claim', 'def claim_removed'))
        failures = module.verify(self.app)
        self.assertTrue(any('assignments claim route and action' in item for item in failures))

    def test_rejects_lost_instagram_expiry_assignment(self):
        path = self.app / 'services/evolution_hub/channel_connected_handler.rb'
        path.write_text(path.read_text().replace('channel.expires_at = parsed_expires_at if parsed_expires_at', 'channel.expires_at = nil'))
        failures = module.verify(self.app)
        self.assertTrue(any('Instagram token expiry preservation' in item for item in failures))

    def test_rejects_legacy_default_guard_on_entry_publish(self):
        path = self.app / 'controllers/api/v1/knowledge_entries_controller.rb'
        content = path.read_text()
        start = content.index('  def publish')
        end = content.index('  def archive', start)
        path.write_text(content[:start] + content[start:end].replace('target', 'target.legacy_default? && target') + content[end:])
        failures = module.verify(self.app)
        self.assertTrue(any('legacy_default?' in item for item in failures))

    def test_rejects_legacy_default_guard_on_update(self):
        path = self.app / 'controllers/api/v1/knowledge_entries_controller.rb'
        path.write_text(path.read_text().replace('def update', 'def update\n    return forbidden unless target.legacy_default?'))
        self.assertTrue(any('update restricts' in item for item in module.verify(self.app)))

    def test_rejects_missing_assignments_claim_route(self):
        route_path = self.app.parent / 'config/routes.rb'
        route_path.write_text(route_path.read_text().replace("post 'assignments/claim', to: 'conversations/assignments#claim'", ''))
        failures = module.verify(self.app)
        self.assertTrue(any('assignments claim route and action' in item for item in failures))


if __name__ == '__main__':
    unittest.main()
