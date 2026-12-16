"""Keep the initial automatic release limited to isolated staging QA."""
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


def load_workflow(name):
    path = ROOT / '.github' / 'workflows' / name
    return yaml.safe_load(path.read_text())


class ProductionWorkflowContract(unittest.TestCase):
    def test_auto_release_is_staging_only_and_starts_after_main_ci(self):
        workflow = load_workflow('auto-release.yml')
        events = workflow.get('on', workflow.get(True))
        self.assertEqual(events['workflow_run']['workflows'], ['CI'])
        self.assertEqual(events['workflow_run']['types'], ['completed'])
        self.assertEqual(events['workflow_run']['branches'], ['main'])
        gate = workflow['jobs']['validate']['if']
        for condition in (
            "github.event.workflow_run.conclusion == 'success'",
            "github.event.workflow_run.event == 'push'",
            "github.event.workflow_run.head_branch == 'main'",
            'github.event.workflow_run.head_repository.full_name == github.repository',
        ):
            self.assertIn(condition, gate)
        self.assertEqual(workflow['concurrency']['group'], 'evocrm-staging-release')
        self.assertIs(workflow['concurrency']['cancel-in-progress'], False)
        self.assertEqual(set(workflow['jobs']), {'validate', 'images', 'qa-on-vps'})
        self.assertNotIn('production', (ROOT / '.github/workflows/auto-release.yml').read_text())

    def test_only_crm_and_frontend_are_built_from_pinned_gitlinks(self):
        workflow = load_workflow('auto-release.yml')
        modules = {item['name']: item for item in workflow['jobs']['images']['strategy']['matrix']['include']}
        self.assertEqual(set(modules), {'crm', 'frontend', 'processor', 'runtime'})
        verify = next(step for step in workflow['jobs']['images']['steps']
                      if step.get('name') == 'Verify pinned component revision')
        self.assertIn('git rev-parse "$RELEASE_SHA:$SOURCE_PATH"', verify['run'])
        self.assertNotIn('refs/heads/main', verify['run'])
        image_checkout = next(step for step in workflow['jobs']['images']['steps']
                              if step.get('name') == 'Checkout pinned modules')
        self.assertEqual(
            image_checkout['env']['SUBMODULES_TO_CHECKOUT'],
            '["evo-ai-crm-community","sofia-central-frontend","evo-ai-processor-community","evo-bot-runtime"]')
        validate_checkout = next(step for step in workflow['jobs']['validate']['steps']
                                  if step.get('name') == 'Checkout pinned modules')
        self.assertEqual(validate_checkout['env']['SUBMODULES_TO_CHECKOUT'],
                         image_checkout['env']['SUBMODULES_TO_CHECKOUT'])

    def test_images_are_immutable_and_tag_namespace_is_separate(self):
        text = (ROOT / '.github/workflows/auto-release.yml').read_text()
        self.assertIn('provenance: mode=max', text)
        self.assertIn('sbom: true', text)
        self.assertIn('crcn-release-${{ matrix.name }}:sha-${{ env.RELEASE_SHA }}-run-${{ github.run_id }}-attempt-${{ github.run_attempt }}', text)
        self.assertNotIn('crcn-release-${{ matrix.name }}:latest', text)
        self.assertNotIn(':teste', text)

    def test_manual_run_is_also_limited_to_main_and_stage_only(self):
        workflow = load_workflow('auto-release.yml')
        events = workflow.get('on', workflow.get(True))
        self.assertIn('workflow_dispatch', events)
        gate = workflow['jobs']['validate']['if']
        self.assertIn("github.event_name == 'workflow_dispatch'", gate)
        self.assertIn("github.ref == 'refs/heads/main'", gate)

    def test_staging_cycle_runs_and_confirms_rollback_cleanup(self):
        workflow = load_workflow('auto-release.yml')
        qa_job = workflow['jobs']['qa-on-vps']
        self.assertEqual(qa_job['environment'], 'staging')
        steps = qa_job['steps']
        names = [step.get('name') for step in steps]
        build_index = names.index('Build four-component staging request')
        staging_index = names.index('Run isolated staging QA and rollback')
        status_index = names.index('Confirm staging resources were cleaned up')
        self.assertLess(build_index, staging_index)
        self.assertLess(staging_index, status_index)
        self.assertIn('selective-stage < selective-request.json', steps[staging_index]['run'])
        self.assertIn('release_manifest_sha256', steps[staging_index]['run'])
        self.assertIn('rollback_rehearsed', steps[staging_index]['run'])
        self.assertIn('STAGING_MONITOR_EXECUTOR_KEY', steps[status_index]['env']['DEPLOY_KEY'])
        self.assertIn('state\") == \"idle', steps[status_index]['run'])
        self.assertIn('RELEASE_SHA', steps[staging_index]['env'])

    def test_forced_ssh_entrypoint_accepts_only_selective_operations(self):
        entrypoint = (ROOT / 'scripts/deploy/ssh-entrypoint.sh').read_text()
        self.assertIn('selective-promote) exec /usr/bin/sudo -n /usr/local/sbin/evocrm-release-dispatch selective-promote ;;', entrypoint)
        self.assertNotIn('selective-stage', entrypoint)
        self.assertNotIn('rehearse', entrypoint)
        self.assertIn("*) printf '%s\\n' 'Unsupported executor operation'", entrypoint)

    def test_staging_deploy_ssh_entrypoint_cannot_promote_production(self):
        entrypoint = (ROOT / 'scripts/deploy/staging-ssh-entrypoint.sh').read_text()
        dispatcher = (ROOT / 'scripts/deploy/staging-dispatch.py').read_text()
        self.assertIn('selective-stage) exec /usr/bin/sudo -n /usr/local/sbin/evocrm-staging-dispatch selective-stage ;;', entrypoint)
        self.assertIn('rehearse) exec /usr/bin/sudo -n /usr/local/sbin/evocrm-staging-dispatch rehearse ;;', entrypoint)
        self.assertNotIn('selective-promote', entrypoint + dispatcher)


class MonitoringWorkflowContract(unittest.TestCase):
    def test_issue_reporter_has_minimal_permission_and_failure_deduplication(self):
        path = ROOT / '.github/workflows/deploy-failure-issue.yml'
        workflow = yaml.safe_load(path.read_text())
        self.assertEqual(workflow['permissions'], {'issues': 'write'})
        report = workflow['jobs']['report']
        self.assertIn("github.event.workflow_run.conclusion == 'failure'", report['if'])
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", report['if'])
        run = report['steps'][0]['run']
        self.assertIn('deploy-run:$RUN_ID', run)
        self.assertIn('--paginate', run)
        self.assertIn('--slurp', run)
        self.assertIn('json.load(sys.stdin)', run)
        self.assertNotIn('--slurp "repos/$GH_REPO/issues?state=all&per_page=100" --jq', run)
        self.assertIn('issue.get("body") or ""', run)
        self.assertIn('gh issue create', run)

    def test_service_monitor_is_opt_in_and_excludes_logs_or_customer_data(self):
        text = (ROOT / '.github/workflows/deploy-failure-issue.yml').read_text()
        workflow = yaml.safe_load(text)
        self.assertIn("vars.EVOCRM_MONITOR_ENABLED == 'true'", workflow['jobs']['monitor']['if'])
        self.assertIn('environment: production', text)
        self.assertIn('selective-status', text)
        self.assertIn('evocrm-public-probe', text)
        self.assertIn('Nenhum log ou dado de cliente foi incluído', text)
        self.assertNotIn('docker logs', text)

    def test_staging_monitor_is_separate_opt_in_and_uses_only_staging_credentials(self):
        text = (ROOT / '.github/workflows/deploy-failure-issue.yml').read_text()
        workflow = load_workflow('deploy-failure-issue.yml')
        events = workflow.get('on', workflow.get(True))
        self.assertIn('workflow_dispatch', events)
        monitor = workflow['jobs']['monitor-staging']
        self.assertIn("vars.EVOCRM_STAGING_MONITOR_ENABLED == 'true'", monitor['if'])
        self.assertIn("github.event_name == 'workflow_dispatch'", monitor['if'])
        self.assertEqual(monitor['environment'], 'staging')
        step = monitor['steps'][0]
        self.assertIn('STAGING_MONITOR_EXECUTOR_KEY', step['env']['DEPLOY_KEY'])
        self.assertIn('STAGING_MONITOR_EXECUTOR_KNOWN_HOSTS', step['env']['DEPLOY_KNOWN_HOSTS'])
        self.assertIn('staging-status', step['run'])
        self.assertIn('evocrm-stage-monitor@$DEPLOY_HOST', step['run'])
        self.assertIn('for attempt in 1 2 3', step['run'])
        self.assertIn('sleep 10', step['run'])
        self.assertIn('"idle","cycle-in-progress"', step['run'])
        self.assertIn('import json,os,re,sys', step['run'])
        self.assertIn('import json,os,re,sys', step['run'])
        self.assertIn('evocrm-staging-probe', text)
        self.assertIn('gh issue create', monitor['steps'][1]['run'])
        self.assertNotIn('docker logs', monitor['steps'][1]['run'])

    def test_staging_status_is_a_fixed_read_only_forced_command(self):
        entrypoint = (ROOT / 'scripts/deploy/staging-monitor-ssh-entrypoint.sh').read_text()
        dispatcher = (ROOT / 'scripts/deploy/staging-status-dispatch.py').read_text()
        script = (ROOT / 'scripts/deploy/staging-status.py').read_text()
        self.assertIn('staging-status) exec /usr/bin/sudo -n /usr/local/sbin/evocrm-staging-status-dispatch ;;', entrypoint)
        self.assertIn('os.geteuid() != 0 or sys.argv[1:]', dispatcher)
        self.assertIn("RESOURCE = 'w3ic7aoj22xbx6ljsb7evu6f'", script)
        self.assertIn('label=com.docker.compose.project=', script)
        self.assertNotIn('subprocess.run([\'docker\', \'restart\'', script)
        self.assertNotIn('docker compose', script)


if __name__ == '__main__':
    unittest.main()
