"""Keep production deployment behind the reviewed release workflow."""
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


def load_workflow(name):
    path = ROOT / '.github' / 'workflows' / name
    return yaml.safe_load(path.read_text())


class ProductionWorkflowContract(unittest.TestCase):
    def test_only_the_release_workflow_can_promote_production(self):
        self.assertFalse((ROOT / '.github/workflows/deploy-production.yml').exists())
        self.assertTrue((ROOT / '.github/workflows/auto-release.yml').is_file())

    def test_release_starts_only_after_successful_main_ci_push(self):
        workflow = load_workflow('auto-release.yml')
        events = workflow.get('on', workflow.get(True))
        self.assertEqual(events['workflow_run']['workflows'], ['CI'])
        self.assertEqual(events['workflow_run']['types'], ['completed'])
        self.assertEqual(events['workflow_run']['branches'], ['main'])

        gate = workflow['jobs']['runtime-qa']['if']
        for condition in (
            "github.event.workflow_run.conclusion == 'success'",
            "github.event.workflow_run.event == 'push'",
            "github.event.workflow_run.head_branch == 'main'",
            'github.event.workflow_run.head_repository.full_name == github.repository',
        ):
            self.assertIn(condition, gate)

    def test_promotion_requires_build_qa_production_flag_and_environment(self):
        workflow = load_workflow('auto-release.yml')
        jobs = workflow['jobs']
        promote = jobs['promote']
        self.assertEqual(set(promote['needs']), {'images', 'qa-on-vps'})
        self.assertEqual(promote['environment'], 'production')
        self.assertIn("vars.PRODUCTION_DEPLOY_ENABLED == 'true'", promote['if'])
        self.assertIn("github.event_name == 'workflow_run'", promote['if'])
        self.assertIn("needs.images.result == 'success'", promote['if'])
        self.assertIn("needs.qa-on-vps.result == 'success'", promote['if'])
        self.assertEqual(workflow['concurrency']['group'], 'evocrm-main-release')
        self.assertIs(workflow['concurrency']['cancel-in-progress'], False)

    def test_executor_transport_uses_only_fixed_forced_commands(self):
        workflow = load_workflow('auto-release.yml')
        promote_steps = workflow['jobs']['promote']['steps']
        promote_transport = next(step for step in promote_steps if step.get('name') == 'Send to restricted host executor')
        self.assertIn('"evocrm-deploy@$DEPLOY_HOST" < request.json', promote_transport['run'])
        self.assertNotIn('DEPLOY_COMMAND', promote_transport['run'])

    def test_release_images_are_immutable_and_cannot_move_latest(self):
        text = (ROOT / '.github/workflows/auto-release.yml').read_text()
        self.assertIn('provenance: mode=max', text)
        self.assertIn('sbom: true', text)
        self.assertIn('crcn-release-${{ matrix.name }}:sha-${{ env.RELEASE_SHA }}-run-${{ github.run_id }}-attempt-${{ github.run_attempt }}', text)
        self.assertNotIn('crcn-release-${{ matrix.name }}:latest', text)
        self.assertNotIn(':teste', text)

    def test_manual_run_is_staging_only_and_limited_to_main(self):
        workflow = load_workflow('auto-release.yml')
        events = workflow.get('on', workflow.get(True))
        self.assertIn('workflow_dispatch', events)
        gate = workflow['jobs']['runtime-qa']['if']
        self.assertIn("github.event_name == 'workflow_dispatch'", gate)
        self.assertIn("github.ref == 'refs/heads/main'", gate)
        self.assertIn("github.event_name == 'workflow_run'", workflow['jobs']['promote']['if'])
        self.assertIn("github.event_name == 'workflow_run'", workflow['jobs']['promote-selective']['if'])

    def test_selective_candidate_staging_precedes_full_release_rehearsal(self):
        workflow = load_workflow('auto-release.yml')
        qa_job = workflow['jobs']['qa-on-vps']
        self.assertEqual(qa_job['environment'], 'staging')
        steps = qa_job['steps']
        names = [step.get('name') for step in steps]
        build_index = names.index('Build selective CRM/frontend staging request')
        staging_index = names.index('Run isolated selective staging and rollback')
        rehearsal_index = names.index('Send to restricted host executor')
        self.assertLess(build_index, staging_index)
        self.assertLess(staging_index, rehearsal_index)
        self.assertIn('selective-stage < selective-request.json', steps[staging_index]['run'])
        self.assertIn('release_manifest_sha256', steps[staging_index]['run'])
        self.assertIn('rollback_rehearsed', steps[staging_index]['run'])
        self.assertIn('RELEASE_SHA', steps[staging_index]['env'])
        for step in (steps[staging_index], steps[rehearsal_index]):
            self.assertIn('STAGING_DEPLOY_EXECUTOR_KEY', step['env']['DEPLOY_KEY'])
            self.assertNotIn('secrets.DEPLOY_EXECUTOR_KEY', str(step['env']))
            self.assertIn('evocrm-stage-deploy@$DEPLOY_HOST', step['run'])

    def test_selective_promotion_is_separately_gated_and_exclusive(self):
        workflow = load_workflow('auto-release.yml')
        jobs = workflow['jobs']
        selective = jobs['promote-selective']
        self.assertEqual(set(selective['needs']), {'images', 'qa-on-vps'})
        self.assertEqual(selective['environment'], 'production')
        self.assertIn("vars.PRODUCTION_SELECTIVE_DEPLOY_ENABLED == 'true'", selective['if'])
        self.assertIn("vars.PRODUCTION_DEPLOY_ENABLED != 'true'", selective['if'])
        full = jobs['promote']
        self.assertIn("vars.PRODUCTION_SELECTIVE_DEPLOY_ENABLED != 'true'", full['if'])
        command = next(step for step in selective['steps'] if step.get('name') == 'Promote only CRM, Sidekiq, and frontend')
        self.assertIn('selective-promote < selective-request.json', command['run'])
        self.assertIn("result.get('result') == 'healthy'", command['run'])
        self.assertIn("'evocrm_crm_sidekiq'", command['run'])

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
