import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    'checkout_submodules', ROOT / '.github/scripts/checkout-submodules.py')
checkout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checkout)


class SelectedModuleCheckout(unittest.TestCase):
    def test_defaults_to_all_approved_modules(self):
        self.assertEqual(checkout.selected_modules({}), checkout.MODULES)

    def test_accepts_only_approved_unique_modules(self):
        selected = ['evo-ai-crm-community', 'sofia-central-frontend']
        self.assertEqual(
            checkout.selected_modules({'SUBMODULES_TO_CHECKOUT': json.dumps(selected)}),
            tuple(selected))

    def test_rejects_invalid_module_selections(self):
        values = (
            'not-json', '[]', '["unapproved"]',
            '["evo-ai-crm-community","evo-ai-crm-community"]',
            '[1]', '{}',
        )
        for raw in values:
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                checkout.selected_modules({'SUBMODULES_TO_CHECKOUT': raw})


if __name__ == '__main__':
    unittest.main()
