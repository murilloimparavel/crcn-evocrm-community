"""Local restore evidence and the independently tested Auth rollout."""
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import urllib.error
import urllib.request

import yaml

ROOT = Path('/data/evocrm-deploy-executor')
DB = 'postgres-tzbydmxtjuilf4xq2gow9gcs'
AUTH = ('evocrm_auth', 'evocrm_auth_sidekiq')
REPO = 'ghcr.io/murilloimparavel/evo-auth-knowledge-release'
PREVIOUS = REPO + ':sha-398bdeba32ed621cb31504fd4feaba6bd0ec7acf'
PREVIOUS_ID = 'sha256:0fe08b96bb291ab15952cc014d9e30b41e6f0e908793c3c9267f7038ddc76450'
DIGEST = 'sha256:135235b1e93132d02462206977fa5448f5af6ce841454bb6218f9654f48d7887'
REF = REPO + '@' + DIGEST


def db_id():
    return subprocess.check_output(['docker', 'inspect', '--format', '{{.Id}}', DB],
                                   timeout=15, text=True).strip()


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_local(receipt, database, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    age = (now - dt.datetime.fromisoformat(receipt['started_at'])).total_seconds()
    if not 0 <= age <= 86400 or receipt['database'] != database or not database:
        raise ValueError('Local restore stale or database changed')
    path = Path(receipt['archive'])
    if path.resolve() != path or path.parent.parent != ROOT or not path.parent.name.startswith('local-'):
        raise ValueError('Unexpected archive location')
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
            or not info.st_size or receipt['restored'] is not True or checksum(path) != receipt['sha256']):
        raise ValueError('Local archive or restore evidence invalid')


def record(directory, started, database):
    archive, = directory.glob('*.dump')
    if not (directory / 'restore.log').read_text().splitlines()[-1].startswith('Restore verified: '):
        raise ValueError('Missing successful restore')
    proof = dict(archive=str(archive), started_at=started, database=database, restored=True,
                 sha256=Path(str(archive) + '.sha256').read_text().split()[0])
    verify_local(proof, db_id())
    tmp = directory / 'receipt.tmp'
    with tmp.open('x') as stream:
        json.dump(proof, stream)
    os.replace(tmp, ROOT / 'local-restore.private.json')


def backup():
    if os.geteuid() != 0:
        raise SystemExit('Root required')
    os.umask(0o077)
    with (ROOT / 'deployment.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        started = dt.datetime.now(dt.timezone.utc).isoformat()
        database = db_id()
        directory = Path(tempfile.mkdtemp(dir=ROOT, prefix='local-'))
        env = dict(os.environ, BACKUP_DIR=str(directory), RESTORE_POSTGRES_IMAGE=
                   'pgvector/pgvector@sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b')
        with (directory / 'restore.log').open('x') as log:
            subprocess.run(['bash', str(ROOT / 'bin/backup-restore.sh')], env=env,
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=3600)
        record(directory, started, database)


def verify_auth(doc, inspect, resource, previous=False):
    expected, identity = (PREVIOUS, PREVIOUS_ID) if previous else (REF, DIGEST)
    for name in AUTH:
        live = inspect(name + '-' + resource)
        if (doc['services'][name]['image'] != expected or live['Config']['Image'] != expected
                or live['Image'] != identity or not live['State']['Running']
                or live['State']['Health']['Status'] != 'healthy'):
            raise ValueError('Unexpected Auth baseline or unhealthy service')


def check_anonymous_profile():
    request = urllib.request.Request('https://crm.caldasindica.com/api/v1/profile',
                                     headers={'User-Agent': 'EvoCRM-Healthcheck/1.0'})
    try:
        with urllib.request.urlopen(request, timeout=20):
            raise ValueError('Unauthenticated profile accepted')
    except urllib.error.HTTPError as error:
        if error.code != 401 or error.url != request.full_url:
            raise


def promote_auth(api, client, hooks, request, config, check, root):
    before = hooks.stores()
    raw = client.current()
    doc = yaml.safe_load(raw)
    verify_auth(doc, api.monitor.docker_inspect, api.SERVICE_RESOURCE, previous=True)
    if api.image_id(PREVIOUS) != PREVIOUS_ID or api.image_id(REF) != DIGEST:
        raise ValueError('Auth or rollback image mismatch')
    for name in AUTH:
        doc['services'][name]['image'] = REF
    release = dict(resource=api.SERVICE_RESOURCE, targets=AUTH, images=dict.fromkeys(AUTH, REF),
                   expected_compose_sha256=api.adapter.compose_hash(raw), previous_compose=raw,
                   candidate_compose=yaml.safe_dump(doc, sort_keys=False))

    def smoke():
        verify_auth(yaml.safe_load(client.current()), api.monitor.docker_inspect, api.SERVICE_RESOURCE)
        if hooks.stores() != before:
            raise ValueError('Datastores changed')
        hooks.smoke()
        check_anonymous_profile()

    check_anonymous_profile()
    hooks.SELECTIVE_WORKERS = ('evocrm_auth_sidekiq',)
    check()
    try:
        hooks.selective_drain()
        api.require_current_main(config, request)
        api.adapter._promote(client, release, api.adapter.DockerHealth(), smoke, root)
    except api.adapter.ReconciliationRequired:
        raise
    except Exception:
        hooks.selective_resume()
        raise
    hooks.selective_resume()


if __name__ == '__main__':
    backup()
