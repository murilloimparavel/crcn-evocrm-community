from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class StagingBackupContract(unittest.TestCase):
    def test_backup_is_fixed_to_staging_and_restore_is_network_isolated(self):
        script = (ROOT / 'scripts/deploy/staging-backup-restore.sh').read_text()
        self.assertIn("resource='w3ic7aoj22xbx6ljsb7evu6f'", script)
        self.assertIn('source_container="${resource}-postgres-1"', script)
        self.assertIn('pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"', script)
        self.assertNotIn(' -d evocrm ', script)
        self.assertIn("restore_image='pgvector/pgvector@sha256:", script)
        self.assertIn('--network none', script)
        self.assertIn("exec 9>\"$executor_root/cycle.lock\"", script)
        self.assertIn('flock -n 9', script)
        self.assertIn("'offsite_verified': False", script)
        self.assertNotIn('tzbydmxtjuilf4xq2gow9gcs', script)

    def test_backup_refuses_active_writers_and_checks_restore_receipt(self):
        script = (ROOT / 'scripts/deploy/staging-backup-restore.sh').read_text()
        self.assertIn('Stop all staging application writers before the backup.', script)
        self.assertIn('--exit-on-error', script)
        self.assertIn("'database_restore_verified': True", script)
        self.assertIn("'archive_sha256': digest", script)
        self.assertIn("== \"$source_id\"", script)
        self.assertIn("'same_vps': True", script)
        self.assertIn("'offsite_verified': False", script)


if __name__ == '__main__':
    unittest.main()
