import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
import json
import tomllib

MODULE_PATH = Path(__file__).parents[2] / "scripts" / "sofia" / "postvenda_prompt_patch.py"
SPEC = importlib.util.spec_from_file_location("postvenda_prompt_patch", MODULE_PATH)
assert SPEC and SPEC.loader
patch_module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = patch_module
SPEC.loader.exec_module(patch_module)


class PromptPatchTests(unittest.TestCase):
    def setUp(self):
        self.posvenda = '''[triagem_obrigatoria]
bloqueio_checkout = "regra anterior"
regra = "preservar triagem"

[politica_pipeline_prioritaria]
regra = "preservar pipeline"

[reserva_cancelada_prioritaria]
gatilho = "preservar cancelamento"
'''
        self.booking = '''[checkout_booking]
sem_link = "regra anterior"
elegibilidade = "preservar checkout elegível"

[transferencia]
mensagem = "Chame transfer_to_agent uma vez para o agente pai."
parar_apos_transferencia = true

[politica_pipeline_prioritaria]
regra = "preservar pipeline"
'''

    def test_targets_are_toml_valid_and_idempotent(self):
        for name, source in ((patch_module.POSVENDA_NAME, self.posvenda), (patch_module.BOOKING_NAME, self.booking)):
            with self.subTest(name=name):
                once, changed = patch_module.patch_instruction(name, source)
                twice, changed_again = patch_module.patch_instruction(name, once)
                self.assertTrue(changed)
                self.assertFalse(changed_again)
                self.assertEqual(once, twice)
                self.assertNotIn("indique o canal oficial", once)
                self.assertIn("Nunca redirecione", once)
                self.assertIsInstance(tomllib.loads(once), dict)

    def test_only_approved_scalar_changes_and_transfer_contract_is_preserved(self):
        old = tomllib.loads(self.booking)
        patched, _ = patch_module.patch_instruction(patch_module.BOOKING_NAME, self.booking)
        new = tomllib.loads(patched)
        expected = patch_module._replace_document_value(old, patch_module.BOOKING_FIELD, patch_module.BOOKING_RULE)
        expected["prioridade_fila_humana"] = patch_module.BOOKING_PRIORITY
        self.assertEqual(expected, new)
        self.assertEqual(old["transferencia"], new["transferencia"])
        self.assertIn("transfer_to_agent apenas uma vez", new["checkout_booking"]["sem_link"])
        self.assertIn("transfer_to_human uma vez", new["checkout_booking"]["sem_link"])
        self.assertIn("não deve devolver", new["checkout_booking"]["sem_link"])
        self.assertIn("Não consegui encaminhar", new["checkout_booking"]["sem_link"])

    def test_postvenda_handles_failure_without_repeating_or_releasing_link(self):
        patched, _ = patch_module.patch_instruction(patch_module.POSVENDA_NAME, self.posvenda)
        value = tomllib.loads(patched)["triagem_obrigatoria"]["bloqueio_checkout"]
        self.assertIn("transfer_to_human uma única vez", value)
        self.assertIn("Não consegui encaminhar", value)
        self.assertIn("não repita no turno", value)
        self.assertIn("Não gere, reenvie ou libere link", value)

    def test_candidate_generation_is_private_and_does_not_change_source(self):
        records = [
            {"name": patch_module.POSVENDA_NAME, "instruction": self.posvenda},
            {"name": patch_module.BOOKING_NAME, "instruction": self.booking},
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "prompts.jsonl"
            source.write_text("".join(json.dumps(x) + "\n" for x in records))
            original_bytes = source.read_bytes()
            first, second = patch_module.build_candidates(source, root / "private")
            self.assertEqual(source.read_bytes(), original_bytes)
            for candidate in (first, second):
                self.assertEqual(candidate.stat().st_mode & 0o777, 0o600)
                self.assertIsInstance(tomllib.loads(candidate.read_text()), dict)
            first_bytes, second_bytes = first.read_bytes(), second.read_bytes()
            patch_module.build_candidates(source, root / "private")
            self.assertEqual(first.read_bytes(), first_bytes)
            self.assertEqual(second.read_bytes(), second_bytes)

    def test_malformed_or_unsupported_source_fails_closed(self):
        with self.assertRaises(patch_module.PromptPatchError):
            patch_module.patch_instruction(patch_module.POSVENDA_NAME, "not = [ valid")
        with self.assertRaises(patch_module.PromptPatchError):
            patch_module.patch_instruction("unknown", self.posvenda)


if __name__ == "__main__":
    unittest.main()
