#!/usr/bin/env bash
# Staging-only PostgreSQL backup and isolated restore check. Never targets production.
set -euo pipefail
umask 077
[[ "$#" -eq 0 && "$EUID" -eq 0 ]] || exit 2

resource='w3ic7aoj22xbx6ljsb7evu6f'
source_container="${resource}-postgres-1"
restore_image='pgvector/pgvector@sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b'
folder='/data/evocrm-staging/backups'
receipt='/data/evocrm-staging/backup-restore-receipt.json'
executor_root='/data/evocrm-deploy-executor'
restore_id="evocrm-staging-restore-$(date -u +%Y%m%dT%H%M%SZ)-$$"
restore_volume="${restore_id}-data"
archive=''
started_source=false
mkdir -p "$folder"
chmod 700 "$folder"
[[ -d "$executor_root" ]]
exec 8>"$folder/backup.lock"
flock -n 8 || { echo 'Another staging backup is running.' >&2; exit 6; }
exec 9>"$executor_root/cycle.lock"
flock -n 9 || { echo 'A staging release cycle is running.' >&2; exit 7; }

cleanup() {
  docker rm -f "$restore_id" >/dev/null 2>&1 || true
  docker volume rm "$restore_volume" >/dev/null 2>&1 || true
  if [[ "$started_source" == true ]]; then
    docker stop --time 30 "$source_container" >/dev/null 2>&1 || true
  fi
  if [[ -n "$archive" && -e "$archive.partial" ]]; then rm -f "$archive.partial"; fi
  if [[ -n "$archive" && ! -s "$archive" ]]; then rm -f "$archive"; fi
}
trap cleanup EXIT

docker inspect "$source_container" >/dev/null
source_id="$(docker inspect --format '{{.Id}}' "$source_container")"
[[ "$source_id" =~ ^[0-9a-f]{64}$ ]]
for id in $(docker ps -q --filter "label=com.docker.compose.project=$resource"); do
  name="$(docker inspect --format '{{.Name}}' "$id" | sed 's#^/##')"
  [[ "$name" == "$source_container" ]] || { echo 'Stop all staging application writers before the backup.' >&2; exit 3; }
done

if [[ "$(docker inspect --format '{{.State.Running}}' "$source_container")" != true ]]; then
  docker start "$source_container" >/dev/null
  started_source=true
fi
ready=false
for _ in $(seq 1 60); do
  if docker exec "$source_container" sh -ec 'test -n "$POSTGRES_DB" && pg_isready -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; then ready=true; break; fi
  sleep 1
done
[[ "$ready" == true ]] || { echo 'Staging PostgreSQL did not become ready.' >&2; exit 4; }

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$(mktemp "$folder/staging-postgres-${stamp}-XXXXXX.dump")"
docker exec "$source_container" sh -ec 'PGPASSWORD="$POSTGRES_PASSWORD" exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-acl' > "$archive.partial"
[[ -s "$archive.partial" ]]
[[ "$(docker inspect --format '{{.Id}}' "$source_container")" == "$source_id" ]]
mv "$archive.partial" "$archive"
docker volume create "$restore_volume" >/dev/null
docker run -d --name "$restore_id" --network none --cpus 1 --memory 1g --pids-limit 128 \
  -e POSTGRES_HOST_AUTH_METHOD=trust -v "$restore_volume:/var/lib/postgresql/data" \
  "$restore_image" >/dev/null
ready=false
for _ in $(seq 1 60); do
  if docker exec "$restore_id" pg_isready -q -U postgres; then ready=true; break; fi
  sleep 1
done
[[ "$ready" == true ]] || { echo 'Isolated restore PostgreSQL did not become ready.' >&2; exit 5; }
docker exec "$restore_id" createdb -U postgres restore_check
docker exec -i "$restore_id" pg_restore -U postgres -d restore_check --no-owner --no-acl --exit-on-error < "$archive"
tables="$(docker exec "$restore_id" psql -U postgres -d restore_check -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")"
[[ "$tables" =~ ^[0-9]+$ && "$tables" -gt 0 ]]
archive_sha="$(sha256sum "$archive" | awk '{print $1}')"
archive_bytes="$(stat -c '%s' "$archive")"
python3 - "$receipt" "$archive" "$archive_sha" "$archive_bytes" "$tables" <<'PY'
import datetime, json, os, sys
path, archive, digest, byte_count, tables = sys.argv[1:]
receipt = {
    'resource': 'w3ic7aoj22xbx6ljsb7evu6f',
    'verified_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'source_container': 'w3ic7aoj22xbx6ljsb7evu6f-postgres-1',
    'archive_path': archive,
    'archive_sha256': digest,
    'archive_bytes': int(byte_count),
    'restored_base_tables': int(tables),
    'database_restore_verified': True,
    'same_vps': True,
    'offsite_verified': False,
}
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as stream:
    json.dump(receipt, stream, indent=2)
    stream.write('\n')
PY
if [[ "$started_source" == true ]]; then
  docker stop --time 30 "$source_container" >/dev/null
  started_source=false
fi
[[ "$(docker inspect --format '{{.State.Running}}' "$source_container")" == false ]]
printf '{"backup_verified":true,"database_restore_verified":true,"restored_base_tables":%s,"same_vps":true,"offsite_verified":false}\n' "$tables"
