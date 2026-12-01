#!/bin/bash
# cbrowser release deployment (t027, t051).
#
# Replaces the historical "build twice, overwrite compose.env, restart
# Caddy unconditionally, print the admin password" flow with immutable
# releases:
#
#   deploy    resolve pinned images, seed fonts, and activate the release
#             only after the existing database and readiness gates pass.
#   rollback  re-deploy the previous (or a named) release after checking
#             it still offers the readiness capability, its migration
#             head belongs to the current Alembic revision chain, and its
#             head equals the live database stamp (no downgrade: a stale
#             same-generation head and a retired-generation release are
#             both refused, including old t042 releases that would need the
#             deleted ALLOWED_ORIGINS — refuse, no compat); its compose
#             file fingerprint must still match the working tree (no mixed
#             old-images/new-compose); the same readiness verification
#             runs before success is claimed.
#   restore   stop the stack and copy a backup file back into the database
#             volume (stale -wal/-shm removed first); the user re-deploys
#             afterwards.  Never deletes the backup.
#   env-backup [point-dir]
#             capture a full environment restore point (database volume
#             plus every Profile user data directory, one quiescent set
#             with a verifiable manifest) via scripts/restore_point.py;
#             refuses while any Profile has an actual writer.  Credential
#             files are prerequisites listed by name only, never copied.
#   env-restore <point-dir>
#             stop the stack and restore an environment restore point as
#             one validated set (staging validation, journaled switch,
#             pre-restore set retained); the user re-deploys afterwards.
#   status    print the current/previous release ids (never secrets).
#
# Credentials: the admin password is user-provided and must already exist
# at $CBROWSER_SECRETS_DIR/admin_password; missing prerequisites are
# listed together and the script exits before changing anything.  The
# container-internal keys are generated once (0600) when missing and are
# never printed; output only names the password file location.
#
# Instance identity is parameterized (project, prefix, data root,
# secrets dir, HTTPS port) so a second isolated instance can coexist on
# the same Docker daemon (used by t032).
#
# t080 / ADR 029: formal runtime storage is the per-prefix named volumes
# (<prefix>-db / -data / -fonts / -runtime, see compose.yaml).  The
# CBROWSER_DATA_ROOT string remains the instance-identity material and
# the Supervisor's container-internal mount path for the data volume;
# it no longer names a host directory holding live data.  Legacy host
# data/fonts trees are migration sources for
# scripts/storage_migration.py only — deploy never moves them.  Release
# env/manifest records carry the volume identities (CBROWSER_*_VOLUME /
# "storage_volumes").  The deployment instance id is
# derived deterministically from (prefix, data root) and written to the
# com.cbrowser.instance-id label on every control-plane service,
# sandbox, helper and network: it is the sole ownership test for the
# prefix-conflict check, replacing the old <prefix>-profiles project-name
# exemption.  Each instance also derives a /16 media subnet pool from the
# same identity; a foreign pool overlapping ours refuses the deploy.
# A prefix already owned by a different deployment is refused before
# anything starts; a malformed prefix is refused even earlier.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

COMMAND="${1:-deploy}"
if [ "$#" -gt 0 ]; then shift; fi

PROJECT="${CBROWSER_COMPOSE_PROJECT:-cbrowser}"
PREFIX="${CBROWSER_PREFIX:-cbrowser}"

NET_CONFIG_PY="${CBROWSER_PYTHON:-}"
if [ -z "$NET_CONFIG_PY" ]; then
  if [ -x "$ROOT/.venv/bin/python" ]; then
    NET_CONFIG_PY="$ROOT/.venv/bin/python"
  else
    NET_CONFIG_PY="python3"
  fi
fi

# t054: the default HTTPS port is the single constant in
# cbrowser.network_config (DEFAULT_HTTPS_PORT) — no literal copy here.
DEFAULT_HTTPS_PORT="$(PYTHONPATH="$ROOT/src/backend${PYTHONPATH:+:$PYTHONPATH}" \
  "$NET_CONFIG_PY" -c 'from cbrowser.network_config import DEFAULT_HTTPS_PORT; print(DEFAULT_HTTPS_PORT)')"
HTTPS_PORT="${CBROWSER_HTTPS_PORT:-$DEFAULT_HTTPS_PORT}"
# Remember whether the operator named the data root explicitly. The
# implicit default comes from `pwd`, whose casing can change after a
# case-only checkout rename on macOS; only that implicit default may be
# aligned to the already-deployed spelling (see derive_instance_identity).
# An explicitly provided value is always honoured verbatim.
USER_SET_DATA_ROOT=0
USER_SET_SECRETS_DIR=0
USER_SET_FONTS_DIR=0
USER_SET_DEPLOY_DIR=0
if [ -n "${CBROWSER_DATA_ROOT:-}" ]; then
  USER_SET_DATA_ROOT=1
fi
if [ -n "${CBROWSER_SECRETS_DIR:-}" ]; then
  USER_SET_SECRETS_DIR=1
fi
if [ -n "${CBROWSER_FONTS_DIR:-}" ]; then
  USER_SET_FONTS_DIR=1
fi
if [ -n "${CBROWSER_DEPLOY_DIR:-}" ]; then
  USER_SET_DEPLOY_DIR=1
fi
DATA_ROOT="${CBROWSER_DATA_ROOT:-$ROOT/data/instance}"
SECRETS_DIR="${CBROWSER_SECRETS_DIR:-$ROOT/config/deploy/secrets}"
DEPLOY_DIR="${CBROWSER_DEPLOY_DIR:-$ROOT/config/deploy}"
RELEASES_DIR="$DEPLOY_DIR/releases"
BACKUP_DIR="$DEPLOY_DIR/backups"
POINTER_FILE="$DEPLOY_DIR/release_pointer.json"
FONTS_DIR="${CBROWSER_FONTS_DIR:-$ROOT/data/fonts}"
UP_WAIT_TIMEOUT="${CBROWSER_DEPLOY_DEADLINE_SEC:-600}"
VERIFY_DEADLINE="${CBROWSER_VERIFY_DEADLINE_SEC:-300}"

# Filled by check_database_schema_generation / backup_database.
CURRENT_DB_STAMP=""
DATABASE_BACKUP_PATH=""

# The resource prefix is a Docker label value and a compose project
# fragment: validate it before any Docker operation (A22).
if [[ ! "$PREFIX" =~ ^[a-z0-9][a-z0-9_]*$ ]]; then
  echo "Refusing to start: CBROWSER_PREFIX '$PREFIX' is invalid (must match ^[a-z0-9][a-z0-9_]*\$)." >&2
  exit 1
fi

# t035: the single baseline Alembic revision.  Membership in the shipped
# revision chain is decided by the chain itself, not by equality with this
# baseline: after the first deploy the live database is stamped at the
# chain head, and only a stamp outside the shipped chain belongs to the
# retired 0001-0009 schema generation and must be rebuilt, never upgraded
# in place.  Kept in sync with the API-side constant in
# cbrowser/adapters/database/migrations.py.
BASELINE_REVISION="b7e1c9d4a2f3"
REBUILD_GUIDANCE="This database was created by a retired cbrowser schema generation (0001-0009). Rebuild the data directory from scratch: stop the stack, move the old data root aside, then start with an empty data directory so the baseline schema is created fresh. No in-place data migration is provided (project decision: no formal users before t035)."

export CBROWSER_COMPOSE_PROJECT="$PROJECT"
export CBROWSER_PREFIX="$PREFIX"
export CBROWSER_HTTPS_PORT="$HTTPS_PORT"
export CBROWSER_DATA_ROOT="$DATA_ROOT"
export CBROWSER_SECRETS_DIR="$SECRETS_DIR"
export CBROWSER_FONTS_DIR="$FONTS_DIR"

db_volume_name() {
  # The named volume holding the control-plane database; must match the
  # `db` volume name in compose.yaml.
  printf '%s-db' "$PREFIX"
}

# t080 / ADR 029: the remaining named volumes; names must match
# compose.yaml.  Release records carry these volume identities instead
# of host data/fonts paths (the host directories survive only as
# migration sources for scripts/storage_migration.py).
data_volume_name() { printf '%s-data' "$PREFIX"; }
fonts_volume_name() { printf '%s-fonts' "$PREFIX"; }
runtime_volume_name() { printf '%s-runtime' "$PREFIX"; }

copy_into_data_volume() {
  # copy_into_data_volume <api-image> <host-file> <volume-relative-dir>
  # Copy one host file into the data volume via a throwaway container;
  # the host never writes into a volume directly.
  local api_image="$1" host_file="$2" volume_dir="$3"
  docker run --rm --user=0:0 \
    -v "$(data_volume_name):/data" \
    -v "$(dirname "$host_file"):/src:ro" \
    -v "$ROOT/scripts:/scripts:ro" \
    "$api_image" python3 /scripts/deploy_volume_ops.py copy-into \
      --source "/src/$(basename "$host_file")" --dest-dir "/data/$volume_dir"
}

derive_instance_identity() {
  # A59: the deployment instance id is deterministic in (prefix,
  # data root) — stable across releases and checkouts, so a redeployed
  # Supervisor still claims its running sandboxes; distinct per
  # (prefix, data root).  The media subnet pool derives from the same
  # digest: pool index = digest mod 64, pool = 10.(192+index).0.0/16.
  # The edge subnet derives from the same digest too (t054): index =
  # digest mod 14, subnet = 172.(18+index).0.0/16 — a fixed per-instance
  # /16 that never collides with Docker's default 172.17.0.0/16 bridge,
  # so two instances can coexist on one daemon (t032 dual-instance).
  # The material string is the contract: tests and the Supervisor side
  # must reproduce it byte for byte.
  local out
  out="$(python3 - "$PREFIX" "$DATA_ROOT" "$POINTER_FILE" "$RELEASES_DIR" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

prefix, data_root, pointer_file, releases_dir = sys.argv[1:]
# A case-only checkout rename on macOS still refers to the same data
# directory. Keep its deployed identity, subnet assignments AND the exact
# data-root spelling: already-running Profile containers mount the string
# recorded in the deployed release env, and the Supervisor compares mount
# sources against its own root. Introducing a second spelling of the same
# directory makes reconcile fail closed with PathSecurityError.
pointer = Path(pointer_file)
if pointer.is_file():
    try:
        current = json.loads(pointer.read_text()).get("current")
    except json.JSONDecodeError:
        current = None
    if current:
        env_file = Path(releases_dir) / f"{current}.env"
        deployed = dict(
            line.split("=", 1) for line in env_file.read_text().splitlines()
            if "=" in line and not line.startswith("#")
        )
        old_root = Path(deployed["CBROWSER_DATA_ROOT"])
        if (deployed["CBROWSER_PREFIX"] == prefix
                and old_root.exists() and Path(data_root).exists()
                and old_root.samefile(data_root)):
            print(deployed["CBROWSER_INSTANCE_ID"])
            print(deployed["CBROWSER_MEDIA_SUBNET_POOL"])
            print(deployed["CBROWSER_EDGE_SUBNET"])
            print(deployed["CBROWSER_DATA_ROOT"])
            sys.exit(0)
material = ("cbrowser-instance-v1\0" + prefix + "\0" + data_root).encode()
digest = hashlib.sha256(material).hexdigest()
print(digest[:32])
print("10.%d.0.0/16" % (192 + int(digest, 16) % 64))
print("172.%d.0.0/16" % (18 + int(digest, 16) % 14))
print(data_root)
PY
)"
  CBROWSER_INSTANCE_ID="$(printf '%s' "$out" | sed -n '1p')"
  CBROWSER_MEDIA_SUBNET_POOL="$(printf '%s' "$out" | sed -n '2p')"
  # t054 R1 f001: an explicitly set CBROWSER_EDGE_SUBNET wins over the
  # derived value — the conflict hint tells the operator to set one, so
  # the derivation must not discard it. The explicit value still goes
  # through check_edge_subnet_conflict below (an invalid CIDR is refused
  # there, exit 2), and is recorded in the release env/manifest like the
  # derived value, so rollback keeps using it.
  if [ -z "${CBROWSER_EDGE_SUBNET:-}" ]; then
    CBROWSER_EDGE_SUBNET="$(printf '%s' "$out" | sed -n '3p')"
  fi
  # Only the implicit default (derived from `pwd`) is aligned to the
  # spelling already recorded by the deployed release. An operator who
  # explicitly set CBROWSER_DATA_ROOT keeps their value unchanged; the
  # Supervisor's PathValidator handles that case by filesystem identity.
  ALIGNED_DATA_ROOT="$(printf '%s' "$out" | sed -n '4p')"
  if [ "$USER_SET_DATA_ROOT" -eq 0 ] && [ -n "$ALIGNED_DATA_ROOT" ]; then
    DATA_ROOT="$ALIGNED_DATA_ROOT"
    export CBROWSER_DATA_ROOT="$DATA_ROOT"
  fi
  export CBROWSER_INSTANCE_ID CBROWSER_MEDIA_SUBNET_POOL CBROWSER_EDGE_SUBNET
}

align_checkout_root() {
  # 2026-11-18: `pwd` returns the on-disk casing of the checkout, which
  # can differ from the spelling recorded by the deployed release after a
  # case-only rename. Every host path derived from $ROOT (secrets, fonts,
  # releases, backups) must keep the deployed spelling: otherwise the
  # release env/manifest mixes spellings and the Supervisor compares
  # container mount sources against a differently-cased data root.
  # Only implicit defaults are aligned; explicit operator overrides win.
  if [ "$USER_SET_DATA_ROOT" -ne 0 ] || [ ! -s "$POINTER_FILE" ]; then
    return 0
  fi
  local current env_file aligned
  current="$(read_pointer "$POINTER_FILE")"
  if [ -z "$current" ]; then
    return 0
  fi
  env_file="$RELEASES_DIR/$current.env"
  if [ ! -f "$env_file" ]; then
    return 0
  fi
  aligned="$(python3 - "$env_file" "$ROOT" <<'PY'
import os
import sys
from pathlib import Path

env_file, current_root = sys.argv[1:]
deployed = dict(
    line.split("=", 1)
    for line in Path(env_file).read_text().splitlines()
    if "=" in line and not line.startswith("#")
)
result = current_root
secrets = deployed.get("CBROWSER_SECRETS_DIR")
if secrets:
    candidate = str(Path(secrets).parent.parent.parent)
    if os.path.isdir(candidate) and os.path.samefile(candidate, current_root):
        result = candidate
print(result)
PY
)"
  if [ -z "$aligned" ] || [ "$aligned" = "$ROOT" ]; then
    return 0
  fi
  ROOT="$aligned"
  DATA_ROOT="$ROOT/data/instance"
  if [ "$USER_SET_SECRETS_DIR" -eq 0 ]; then
    SECRETS_DIR="$ROOT/config/deploy/secrets"
  fi
  if [ "$USER_SET_DEPLOY_DIR" -eq 0 ]; then
    DEPLOY_DIR="$ROOT/config/deploy"
    RELEASES_DIR="$DEPLOY_DIR/releases"
    BACKUP_DIR="$DEPLOY_DIR/backups"
    POINTER_FILE="$DEPLOY_DIR/release_pointer.json"
  fi
  if [ "$USER_SET_FONTS_DIR" -eq 0 ]; then
    FONTS_DIR="$ROOT/data/fonts"
  fi
  export CBROWSER_DATA_ROOT="$DATA_ROOT" \
    CBROWSER_SECRETS_DIR="$SECRETS_DIR" \
    CBROWSER_FONTS_DIR="$FONTS_DIR"
}

pools_overlap() {
  # pools_overlap <cidr-a> <cidr-b> : 0 when the two pools overlap.
  python3 - "$1" "$2" <<'PY'
import ipaddress
import sys

try:
    a = ipaddress.ip_network(sys.argv[1])
    b = ipaddress.ip_network(sys.argv[2])
except ValueError:
    raise SystemExit(1)
raise SystemExit(0 if a.overlaps(b) else 1)
PY
}

check_edge_subnet_conflict() {
  # t054: refuse before anything starts when the derived edge subnet
  # overlaps an existing Docker network subnet or a host interface
  # address. Docker would refuse the second bridge network at compose-up
  # time; refusing here names the fix up front.
  # t054 R2 test f005: exclude this instance's own edge network
  # ("${PREFIX}-edge") when its subnet equals the candidate — after the
  # first deploy that network already exists with exactly this subnet,
  # and a redeploy or rollback must not be refused by its own network.
  # The exclusion is name AND subnet (see check_edge_subnet.py): a
  # same-name network with a different subnet is stale and is still
  # refused, with its own remedy on stderr.
  local detail
  if detail="$(python3 "$ROOT/scripts/check_edge_subnet.py" "$CBROWSER_EDGE_SUBNET" --exclude-network "$PREFIX-edge" 2>&1)"; then
    return 0
  fi
  echo "Refusing to start: $detail" >&2
  echo "Choose a different CBROWSER_PREFIX/CBROWSER_DATA_ROOT for this instance (the edge subnet derives from the instance identity), or set an explicit CBROWSER_EDGE_SUBNET." >&2
  exit 1
}

sha256_of_file() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

migration_head() {
  # The alembic head of the shipped source: the revision that no other
  # revision names as its down_revision.  Fails on branches/multiple heads.
  local versions_dir="$ROOT/src/backend/migrations/versions"
  local heads count
  heads="$(awk '
    function clean(line) {
      sub(/^[^"]*"/, "", line)
      sub(/".*$/, "", line)
      sub(/\r$/, "", line)
      return line
    }
    /^revision[^=]*= "/ { revs[clean($0)] = 1 }
    /^down_revision[^=]*= "/ { downs[clean($0)] = 1 }
    END { for (r in revs) if (!(r in downs)) print r }
  ' "$versions_dir"/*.py)"
  count="$(printf '%s\n' "$heads" | grep -c . || true)"
  if [ "$count" -ne 1 ]; then
    echo "cannot determine a single migration head (found $count)" >&2
    return 1
  fi
  printf '%s' "$heads"
}

current_revision_chain() {
  # The Alembic revision ids shipped in this source tree: the current
  # schema generation's revision chain.  A release whose migration head
  # is absent here was built from the retired 0001-0009 chain (t035
  # AC-002) and is not a valid rollback target.
  local versions_dir="$ROOT/src/backend/migrations/versions" file rev
  for file in "$versions_dir"/*.py; do
    [ -f "$file" ] || continue
    rev="$(sed -n 's/^revision[^=]*= "\(.*\)".*/\1/p' "$file" | head -1)"
    [ -n "$rev" ] && printf '%s\n' "$rev"
  done
  return 0
}

current_db_stamp() {
  # current_db_stamp <api-image> : print the live database's Alembic
  # stamp (empty when absent/unclaimed).  The database lives in the named
  # volume; it is read inside a throwaway API-image container via
  # scripts/db_inspect.py (read-only mount), so the host never opens the
  # database file.  Fails closed when the volume holds a database that
  # cannot be read (A44): an unreadable database is refused, never
  # silently treated as "no database".
  local api_image="$1" db_volume stamp rc
  db_volume="$(db_volume_name)"
  set +e
  stamp="$(docker run --rm \
    -v "$db_volume:/db:ro" \
    -v "$ROOT/scripts:/scripts:ro" \
    "$api_image" python3 /scripts/db_inspect.py stamp --db /db/cbrowser.db)"
  rc=$?
  set -e
  if [ "$rc" -ne 0 ]; then
    echo "Failed to inspect database schema generation in volume $db_volume (db_inspect exit $rc)." >&2
    return 1
  fi
  # Command substitution strips trailing newlines; an empty stamp means
  # "no migration generation claimed" and is left to API startup.
  printf '%s' "$stamp" | tr -d '[:space:]'
  return 0
}

check_database_schema_generation() {
  # AC-002 (t035, P1-8): a database stamped with a retired 0001-0009
  # revision must NOT be deployed or rolled back against.  Inspect it
  # read-only inside the API image (current_db_stamp) and fail closed,
  # printing REBUILD_GUIDANCE, before any container is started or pointer
  # moved.  The API image is built first for exactly this reason:
  # building an image changes no data.  Membership is decided by the
  # Alembic revision chain shipped in this source tree
  # (current_revision_chain), not by a single BASELINE_REVISION
  # equality: after the first deploy the live database is stamped at the
  # chain head (0002/0003/0004...), and a baseline-only comparison would
  # mis-kill every second deploy and rollback.  An absent database, one
  # without an alembic_version table and without business tables, or one
  # stamped with any shipped chain member is left for the API to
  # create/upgrade on startup.  A database that already holds business
  # tables but no usable stamp is refused by the API-side guard instead
  # (LegacySchemaError with rebuild guidance, t056 A29).  The database
  # file is never opened for writing here.  Cross-generation
  # rollback (live DB stamped outside the shipped chain, or rollback
  # target head outside the shipped chain) is refused here and at the
  # target check below: rebuild the data directory from scratch, no
  # in-place cross-generation migration and no ALLOWED_ORIGINS compat.
  # Sets CURRENT_DB_STAMP for the backup / legacy-database steps.
  local api_image="$1" current chain
  if ! current="$(current_db_stamp "$api_image")"; then
    return 1
  fi
  CURRENT_DB_STAMP="$current"
  # An empty stamp means "no migration generation claimed" and is left to
  # API startup.
  [ -z "$current" ] && return 0
  chain="$(current_revision_chain)"
  if ! grep -qxF "$current" <<< "$chain"; then
    echo "Refusing to deploy: database in volume $(db_volume_name) is stamped with revision '$current', which is not in the current Alembic revision chain." >&2
    echo "$REBUILD_GUIDANCE" >&2
    return 1
  fi
}

check_legacy_host_database() {
  # AC-004: when the volume holds no database but a database file exists
  # at a legacy host location, say so and how to use it — and never
  # delete, move or overwrite it.  The deploy continues.
  [ -n "$CURRENT_DB_STAMP" ] && return 0
  local legacy seen=""
  for legacy in "$ROOT/data/v2/cbrowser.db" "$DATA_ROOT/cbrowser.db"; do
    case " $seen " in *" $legacy "*) continue ;; esac
    seen+=" $legacy"
    if [ -f "$legacy" ]; then
      echo "NOTE: a database file from a previous data layout exists at $legacy, but the database volume is empty."
      echo "  It was NOT moved or deleted. To use it, run: $0 restore $legacy (after this deploy), or move it aside."
    fi
  done
}

init_storage_volumes() {
  # t080 / ADR 029: create the frozen volume layouts inside the named
  # volumes via a throwaway API container and stamp each volume root
  # with its identity marker (the migration ownership check verifies
  # it).  Idempotent: existing content is never removed, only missing
  # directories are created.  The data volume's own runtime/ and
  # control/gates/ directories are legacy shadows: the Supervisor sees
  # the runtime volume there, and the API mounts the runtime volume at
  # /data/runtime, so neither service reads the shadow copies.
  local api_image="$1"
  docker run --rm --user=0:0 \
    -v "$(data_volume_name):/data" \
    -v "$(runtime_volume_name):/runtime" \
    -v "$(fonts_volume_name):/fonts-vol" \
    -v "$ROOT/scripts:/scripts:ro" \
    "$api_image" python3 /scripts/deploy_volume_ops.py init-layout \
      --data-root /data --runtime-root /runtime \
      --fonts-root /fonts-vol --prefix "$PREFIX"
}

check_legacy_host_storage() {
  # t080: host directories from the pre-volume layout are migration
  # sources only.  When they still hold Profile data, name the
  # migration tool; deploy never moves or deletes those bytes itself.
  if [ -d "$DATA_ROOT/profiles" ] && [ -n "$(ls -A "$DATA_ROOT/profiles" 2>/dev/null)" ]; then
    echo "NOTE: legacy host data root $DATA_ROOT still holds Profile data."
    echo "  Formal runtime storage is now the named volumes ($(data_volume_name), $(fonts_volume_name), $(runtime_volume_name))."
    echo "  The host tree was NOT moved or deleted. Migrate it with scripts/storage_migration.py (inventory first, then run) before relying on this deployment's data."
  fi
}

seed_release_fonts() {
  local bundle=/opt/cbrowser-font-bundle
  docker run --rm --interactive --network none --read-only \
    -v "$(fonts_volume_name):/fonts" --entrypoint python3 "$BROWSER_IMAGE_ID" \
    "$bundle/seed.py" "$bundle/fonts.tar.zst" "$bundle/lock.json" /fonts \
    --compare-lock-from-stdin < "$ROOT/config/font_assets.lock.json"
}

wait_for_font_adoption() {
  local env_file="$1" expected
  expected="$("$NET_CONFIG_PY" -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1]))["sets"]))' config/font_assets.lock.json)"
  compose_with "$env_file" exec -T api python3 - "$UP_WAIT_TIMEOUT" "$expected" <<'PYTHON'
import json
import sqlite3
import sys
import time

required = set(json.loads(sys.argv[2]).items())
deadline = time.monotonic() + float(sys.argv[1])
with sqlite3.connect("file:/data/db/cbrowser.db?mode=ro", uri=True) as database:
    while True:
        verified = set(database.execute(
            "SELECT platform, set_id FROM font_set_assets WHERE state = 'verified'"
        ))
        if required <= verified:
            break
        if time.monotonic() >= deadline:
            raise SystemExit("Bundled platform fonts did not reach verified state")
        time.sleep(1)
PYTHON
}

check_engine_artifact_preflight() {
  local out
  if ! out="$(PYTHONPATH="$ROOT/src/backend${PYTHONPATH:+:$PYTHONPATH}" \
      "$NET_CONFIG_PY" -m cbrowser.engine_artifacts describe --shell)"; then
    echo "Refusing to start: pinned engine artifact verification failed." >&2
    exit 1
  fi
  eval "$out"
  CBROWSER_ENGINE_PLATFORM="${CBROWSER_ENGINE_PLATFORM:-}"
  CBROWSER_ENGINE_BUILD="${CBROWSER_ENGINE_BUILD:-}"
  CBROWSER_ENGINE_VERSION="${CBROWSER_ENGINE_VERSION:-}"
  CBROWSER_ENGINE_ARCHIVE_SHA256="${CBROWSER_ENGINE_ARCHIVE_SHA256:-}"
  CBROWSER_ENGINE_BINARY_SHA256="${CBROWSER_ENGINE_BINARY_SHA256:-}"
  CBROWSER_ENGINE_INTEGRITY_MECHANISM="${CBROWSER_ENGINE_INTEGRITY_MECHANISM:-}"
  CBROWSER_ENGINE_TRUST_SOURCE="${CBROWSER_ENGINE_TRUST_SOURCE:-}"
  CBROWSER_CLOAKBROWSER_PACKAGE="${CBROWSER_CLOAKBROWSER_PACKAGE:-}"
  CLOAKBROWSER_AUTO_UPDATE="${CLOAKBROWSER_AUTO_UPDATE:-false}"
  export CBROWSER_ENGINE_PLATFORM CBROWSER_ENGINE_BUILD CBROWSER_ENGINE_VERSION \
    CBROWSER_ENGINE_ARCHIVE_SHA256 CBROWSER_ENGINE_BINARY_SHA256 \
    CBROWSER_ENGINE_INTEGRITY_MECHANISM CBROWSER_ENGINE_TRUST_SOURCE \
    CBROWSER_CLOAKBROWSER_PACKAGE CLOAKBROWSER_AUTO_UPDATE
}

check_engine_cache_in_volume() {
  # t080: the engine cache lives in the data volume; verification runs
  # inside the API image with the volume mounted (the host no longer
  # holds a cache directory to inspect), reusing the same CLI the host
  # preflight used before the storage migration.
  local api_image="$1"
  if ! docker run --rm \
    -v "$(data_volume_name):/data" \
    -v "$ROOT/scripts:/scripts:ro" \
    "$api_image" python3 /scripts/deploy_volume_ops.py verify-engine-cache \
      --cache-dir /data/engine-cache >/dev/null; then
    echo "Refusing to start: engine cache verification failed in volume $(data_volume_name)." >&2
    exit 1
  fi
}

backup_database() {
  # AC-003: back up the live database (SQLite online-backup API, read-only
  # source) before `up` moves anything.  The backup path is recorded in
  # the release manifest (DATABASE_BACKUP_PATH).  A fresh install (no live
  # database) skips the backup.  A failed backup refuses the deploy.
  local api_image="$1"
  if [ -z "$CURRENT_DB_STAMP" ]; then
    echo "No live database; skipping backup."
    DATABASE_BACKUP_PATH=""
    return 0
  fi
  mkdir -p "$BACKUP_DIR"
  local stamp backup_file
  stamp="$(date +%Y%m%d%H%M%S)"
  backup_file="$BACKUP_DIR/cbrowser-$stamp.db"
  if ! docker run --rm \
    -v "$(db_volume_name):/db" \
    -v "$BACKUP_DIR:/backup" \
    -v "$ROOT/scripts:/scripts:ro" \
    "$api_image" python3 /scripts/db_backup.py \
    --db /db/cbrowser.db --out "/backup/cbrowser-$stamp.db"; then
    echo "Failed to back up the live database; refusing to deploy." >&2
    return 1
  fi
  DATABASE_BACKUP_PATH="$backup_file"
  echo "Database backed up to $backup_file."
}

atomic_write() {
  # atomic_write <path> ; content on stdin
  # Crash-consistent via cbrowser.shared.atomic_write.atomic_write_text
  # (A43): the temp file is fsynced, renamed, and its parent directory is
  # fsynced, so a crash leaves either the old content or the new one.
  PYTHONPATH="$ROOT/src/backend${PYTHONPATH:+:$PYTHONPATH}" \
    "$NET_CONFIG_PY" -c '
import sys
from pathlib import Path

from cbrowser.shared.atomic_write import atomic_write_text

atomic_write_text(Path(sys.argv[1]), sys.stdin.read())
' "$1"
}

network_config() {
  # t054: the only operation is `render` (deterministic Caddyfile for the
  # deploy port). A render failure refuses the deploy with the CLI's exit
  # code; there is no applied-state file to be missing or corrupt anymore.
  local op="${1:-}" read_output rc
  if read_output="$(PYTHONPATH="$ROOT/src/backend${PYTHONPATH:+:$PYTHONPATH}" \
      "$NET_CONFIG_PY" -m cbrowser.network_config_cli "$@")"; then
    printf '%s\n' "$read_output"
  else
    rc=$?
    echo "Refusing to deploy: network_config $op failed (exit $rc)." >&2
    printf 'exit %d\n' "$rc"
  fi
}

read_pointer() {
  # read_pointer <pointer.json> [field=current] : the field's value, or "".
  # A missing, empty or corrupt pointer file reads as "" (no release).
  local file="$1" field="${2:-current}"
  [ -s "$file" ] || return 0
  PYTHONPATH="$ROOT/src/backend${PYTHONPATH:+:$PYTHONPATH}" \
    "$NET_CONFIG_PY" -c '
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        data = json.load(handle)
    value = data.get(sys.argv[2]) if isinstance(data, dict) else None
    print(value if isinstance(value, str) else "")
except (OSError, ValueError):
    print("")
' "$file" "$field"
}

manifest_field() {
  # manifest_field <manifest.json> <field> : top-level string field
  sed -n "s/.*\"$2\": \"\([^\"]*\)\".*/\1/p" "$1" | head -1
}

compose_with() {
  local env_file="$1"
  shift
  # t064: Caddy's forward_auth proof reaches compose interpolation only
  # through this process environment, read from the secret file at call
  # time; it is never written into the release env file or printed.
  local edge_proof=""
  if [ -n "${SECRETS_DIR:-}" ] && [ -s "$SECRETS_DIR/edge_proof_key" ]; then
    edge_proof="$(cat "$SECRETS_DIR/edge_proof_key")"
  fi
  CBROWSER_EDGE_PROOF_SECRET="$edge_proof" \
    docker compose --env-file "$env_file" -f compose.yaml "$@"
}

probe_exec() {
  # probe_exec <env_file> <probe args...> : run the readiness probe inside
  # the Supervisor container; prints its redacted JSON either way and
  # returns the probe exit code.
  local env_file="$1"
  shift
  local out rc
  set +e
  out="$(compose_with "$env_file" exec -T supervisor python3 - "$@" \
    < "$ROOT/scripts/supervisor_readiness_probe.py")"
  rc=$?
  set -e
  if [ -n "$out" ]; then
    printf '%s\n' "$out"
  fi
  return "$rc"
}

service_probe_exec() {
  # service_probe_exec <env_file> <deadline> : t083 service readiness
  # probe inside the Supervisor container (Compose runs no Docker
  # healthchecks anymore; deploy confirms real readiness itself, with
  # one deadline, through the services' control components).
  local env_file="$1"
  local deadline="$2"
  local out rc
  set +e
  out="$(compose_with "$env_file" exec -T supervisor python3 - wait "$deadline" \
    < "$ROOT/scripts/service_readiness_probe.py")"
  rc=$?
  set -e
  if [ -n "$out" ]; then
    printf '%s\n' "$out"
  fi
  return "$rc"
}

wait_services_ready() {
  # wait_services_ready <env_file> : 0 when API, Gateway and Supervisor
  # all report ready within UP_WAIT_TIMEOUT; unknown or unreachable
  # counts as not ready, never as started-equals-ready.
  service_probe_exec "$1" "$UP_WAIT_TIMEOUT"
}

verify_readiness() {
  # verify_readiness <env_file> : 0 when every desired=running Profile is
  # converged per the Supervisor readiness report.
  probe_exec "$1" verify "$VERIFY_DEADLINE"
}

deploy_up_and_verify() {
  # deploy_up_and_verify <release_id> : up + service readiness gate +
  # Profile readiness gate (t083: no Compose healthchecks; readiness is
  # confirmed by deadline-bounded probes, not by process start).
  local release_id="$1"
  local env_file="$RELEASES_DIR/$release_id.env"
  if ! compose_with "$env_file" up -d --no-build; then
    echo "compose up failed (release $release_id)" >&2
    return 1
  fi
  if ! wait_services_ready "$env_file"; then
    echo "services did not reach readiness within ${UP_WAIT_TIMEOUT}s (release $release_id)" >&2
    # Read-only per-Profile diagnostics for the failure report (single
    # readiness snapshot, no new reconcile, no polling); the deploy is a
    # failure regardless of what the probe returns here.
    probe_exec "$env_file" report || true
    return 1
  fi
  if ! verify_readiness "$env_file"; then
    echo "readiness verification failed for release $release_id; previous release remains current" >&2
    return 1
  fi
}

activate_release() {
  # activate_release <release_id> : move current/previous pointers after
  # a verified deploy or rollback.  A single JSON pointer file, written
  # once via the fsyncing atomic writer (A43, AC-017): a crash mid-write
  # leaves either the old pointer or the new one, never a torn file and
  # never a current without its previous.  Atomic, and never touches data.
  local release_id="$1"
  PYTHONPATH="$ROOT/src/backend${PYTHONPATH:+:$PYTHONPATH}" \
    "$NET_CONFIG_PY" -c '
import json
import sys
from pathlib import Path

from cbrowser.shared.atomic_write import atomic_write_text

path = Path(sys.argv[1])
release_id = sys.argv[2]
current = previous = None
if path.is_file():
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            current = data.get("current")
            previous = data.get("previous")
    except (OSError, ValueError):
        pass
if not isinstance(current, str):
    current = None
if not isinstance(previous, str):
    previous = None
if current and current != release_id:
    previous = current
atomic_write_text(
    path,
    json.dumps({"current": release_id, "previous": previous}) + "\n",
)
' "$POINTER_FILE" "$release_id"
}

check_prerequisites() {
  local missing=()
  command -v docker >/dev/null 2>&1 || missing+=("docker CLI not on PATH")
  if command -v docker >/dev/null 2>&1; then
    docker compose version >/dev/null 2>&1 || missing+=("docker compose plugin unavailable")
  fi
  [ -s "$SECRETS_DIR/admin_password" ] || \
    missing+=("user-provided admin password: $SECRETS_DIR/admin_password (create it with mode 0600; it is never generated)")
  if [ "${#missing[@]}" -gt 0 ]; then
    echo "Missing deploy prerequisites:" >&2
    printf ' - %s\n' "${missing[@]}" >&2
    exit 1
  fi
}

ensure_internal_secrets() {
  # Container-internal keys: generated once when missing, 0600, and never
  # printed.  The admin password is NOT handled here (user-provided).
  mkdir -p "$SECRETS_DIR"
  local name file
  for name in supervisor_key agent_key gateway_key gateway_api_key edge_proof_key viewer_grant_key; do
    file="$SECRETS_DIR/$name"
    if [ ! -s "$file" ]; then
      ( umask 077; openssl rand -hex 32 > "$file" )
    fi
    chmod 600 "$file"
  done
  chmod 600 "$SECRETS_DIR/admin_password"
}

check_prefix_conflict() {
  # Refuse when another deployment already owns our resource prefix: its
  # Supervisor would treat this instance's Profiles as orphans (and vice
  # versa).  Scan ALL containers (running or stopped) and attribute by
  # container name and prefix label, not just by the one labelled fixed
  # service: an instance whose Gateway has exited still owns its prefix
  # through its Supervisor and Profile containers.
  #
  # Ownership is decided ONLY by the com.cbrowser.instance-id label
  # (A59/AC-021, strict t069): a prefix-matching container is ours
  # when — and only when — its instance-id equals this instance's
  # CBROWSER_INSTANCE_ID. A missing or mismatched instance-id is
  # foreign in every case, including the same compose project: the
  # project name alone never proves ownership.
  #
  # Media subnet pools (A3) are checked on the same scan, independent of
  # prefix: any other deployment whose pool overlaps ours refuses the
  # deploy, even when its prefix differs.
  local rows name project row_prefix role deployment_id pool
  rows="$(docker ps -a --format '{{.Names}}\t{{.Label "com.docker.compose.project"}}\t{{.Label "com.cbrowser.prefix"}}\t{{.Label "com.cbrowser.role"}}\t{{.Label "com.cbrowser.instance-id"}}\t{{.Label "com.cbrowser.media-subnet-pool"}}' | tr $'\t' '|')"
  # read with a non-whitespace IFS: a tab delimiter would be folded (tab is
  # IFS whitespace), shifting every field left when a label is absent and
  # making deployment_id read as empty. Translate tabs to '|' first so empty
  # labels stay as empty fields, then split on '|'.
  while IFS='|' read -r name project row_prefix role deployment_id pool; do
    [ -n "$name" ] || continue
    if [ -n "$pool" ] && [ -n "$CBROWSER_MEDIA_SUBNET_POOL" ]; then
      case "$deployment_id" in
        "$CBROWSER_INSTANCE_ID") ;;
        *)
          if pools_overlap "$CBROWSER_MEDIA_SUBNET_POOL" "$pool"; then
            echo "Refusing to start: media subnet pool '$CBROWSER_MEDIA_SUBNET_POOL' overlaps pool '$pool' used by container '$name' (another deployment)." >&2
            echo "Choose a different CBROWSER_PREFIX/CBROWSER_DATA_ROOT for this instance (the pool derives from the instance identity)." >&2
            exit 1
          fi
          ;;
      esac
    fi
    case "$name" in
      "$PREFIX"-*) ;;
      *) [ "$row_prefix" = "$PREFIX" ] || continue ;;
    esac
    if [ -n "$CBROWSER_INSTANCE_ID" ] && [ "$deployment_id" = "$CBROWSER_INSTANCE_ID" ]; then
      continue
    fi
    echo "Refusing to start: resource prefix '$PREFIX' is already used by instance (compose project '$project', container '$name')." >&2
    echo "Choose a different CBROWSER_PREFIX/CBROWSER_COMPOSE_PROJECT for this instance." >&2
    exit 1
  done <<< "$rows"
}

load_release_identity() {
  # load_release_identity <env_file> : adopt the instance identity
  # recorded in a release env (project, prefix, port, edge subnet,
  # trusted proxy CIDRs, data root, secrets dir).  Compose interpolation
  # prefers the shell environment over --env-file values, so a rollback
  # must run with the TARGET release's identity, never with whatever the
  # caller's shell exports.  Origin is NOT part of the identity: the
  # Origin whitelist is derived from the deployment port (t054), never
  # from CBROWSER_PUBLIC_ORIGIN / CBROWSER_ALLOWED_ORIGINS (t042: both
  # retired, no compat — old releases needing them are refused by the
  # stamp check below, not adapted).  There is no bind host anymore:
  # Caddy and the Stream UDP mux always bind loopback.
  local env_file="$1" line key value
  while IFS= read -r line; do
    case "$line" in
      CBROWSER_COMPOSE_PROJECT=*|CBROWSER_PREFIX=*|CBROWSER_HTTPS_PORT=*|\
      CBROWSER_EDGE_SUBNET=*|CBROWSER_TRUSTED_PROXY_CIDRS=*|\
      CBROWSER_DATA_ROOT=*|CBROWSER_SECRETS_DIR=*|\
      CBROWSER_INSTANCE_ID=*|CBROWSER_MEDIA_SUBNET_POOL=*|CBROWSER_FONTS_DIR=*|\
      CBROWSER_DB_VOLUME=*|CBROWSER_DATA_VOLUME=*|\
      CBROWSER_FONTS_VOLUME=*|CBROWSER_RUNTIME_VOLUME=*|\
      CBROWSER_ENGINE_BUILD=*|CBROWSER_ENGINE_VERSION=*|\
      CBROWSER_ENGINE_BINARY_SHA256=*|CLOAKBROWSER_AUTO_UPDATE=*|\
      CBROWSER_STREAM_ON_DEMAND=*|CBROWSER_IDLE_SLEEP=*|\
      CBROWSER_IDLE_SLEEP_THRESHOLD=*|CBROWSER_STREAM_IDLE_GRACE_SEC=*|\
      CBROWSER_WAKE_TIMEOUT_SEC=*)
        key="${line%%=*}"
        value="${line#*=}"
        export "$key=$value"
        ;;
    esac
  done < "$env_file"
  PROJECT="$CBROWSER_COMPOSE_PROJECT"
  PREFIX="$CBROWSER_PREFIX"
  HTTPS_PORT="$CBROWSER_HTTPS_PORT"
  DATA_ROOT="$CBROWSER_DATA_ROOT"
  SECRETS_DIR="$CBROWSER_SECRETS_DIR"
  FONTS_DIR="${CBROWSER_FONTS_DIR:-$ROOT/data/fonts}"
}

load_release_images() {
  local mode="$1" manifest="$2" refs service ref id
  refs="$("$NET_CONFIG_PY" "$ROOT/scripts/image_manifest.py" "$mode" "$manifest")"
  while read -r service ref; do
    if [ "$mode" = registry ]; then
      docker pull "$ref"
    fi
    id="$(docker image inspect --format '{{.Id}}' "$ref")"
    if [[ ! "$id" =~ ^sha256:[a-f0-9]{64}$ ]]; then
      echo "Cannot resolve image identity for $service" >&2
      return 1
    fi
    case "$service" in
      api) API_IMAGE_ID="$id" ;;
      browser) BROWSER_IMAGE_ID="$id" ;;
      caddy) CADDY_IMAGE_ID="$id" ;;
      gateway) GATEWAY_IMAGE_ID="$id" ;;
      network_policy) NETWORK_POLICY_IMAGE_ID="$id" ;;
      stream) STREAM_IMAGE_ID="$id" ;;
      supervisor) SUPERVISOR_IMAGE_ID="$id" ;;
    esac
  done <<< "$refs"
}

record_release() {
  local release_id="$1"
  local api_id="$API_IMAGE_ID" browser_id="$BROWSER_IMAGE_ID" caddy_id="$CADDY_IMAGE_ID"
  local gateway_id="$GATEWAY_IMAGE_ID" network_policy_id="$NETWORK_POLICY_IMAGE_ID" stream_id="$STREAM_IMAGE_ID" supervisor_id="$SUPERVISOR_IMAGE_ID"

  local compose_sha caddyfile_sha frontend_sha migration
  compose_sha="$(sha256_of_file "$ROOT/compose.yaml")"
  # t054: the fingerprint hashes the FINAL Caddyfile product rendered for
  # this deploy, never the generator source: a generator change that
  # renders the same file leaves the fingerprint unchanged, while a port
  # change re-renders and changes it.  t080: the render output's
  # CADDYFILE_SHA256 is authoritative (the file now lives in the data
  # volume, not under a host data root).
  caddyfile_sha="${CADDYFILE_SHA256:?render the Caddyfile before recording the release}"
  frontend_sha="${caddy_id#sha256:}"
  migration="$(migration_head)"

  mkdir -p "$RELEASES_DIR"
  cat <<ENV | atomic_write "$RELEASES_DIR/$release_id.env"
CBROWSER_COMPOSE_PROJECT=$PROJECT
CBROWSER_PREFIX=$PREFIX
CBROWSER_HTTPS_PORT=$HTTPS_PORT
CBROWSER_EDGE_SUBNET=$CBROWSER_EDGE_SUBNET
CBROWSER_TRUSTED_PROXY_CIDRS=$CBROWSER_EDGE_SUBNET
CBROWSER_DATA_ROOT=$DATA_ROOT
CBROWSER_SECRETS_DIR=$SECRETS_DIR
CBROWSER_FONTS_DIR=$FONTS_DIR
CBROWSER_DB_VOLUME=$(db_volume_name)
CBROWSER_DATA_VOLUME=$(data_volume_name)
CBROWSER_FONTS_VOLUME=$(fonts_volume_name)
CBROWSER_RUNTIME_VOLUME=$(runtime_volume_name)
CBROWSER_INSTANCE_ID=$CBROWSER_INSTANCE_ID
CBROWSER_MEDIA_SUBNET_POOL=$CBROWSER_MEDIA_SUBNET_POOL
CBROWSER_API_IMAGE=$api_id
CBROWSER_GATEWAY_IMAGE=$gateway_id
CBROWSER_SUPERVISOR_IMAGE=$supervisor_id
CBROWSER_BROWSER_IMAGE=$browser_id
CBROWSER_STREAM_IMAGE=$stream_id
CBROWSER_NETWORK_POLICY_IMAGE=$network_policy_id
CBROWSER_CADDY_IMAGE=$caddy_id
CBROWSER_CADDYFILE_SHA256=$caddyfile_sha
CBROWSER_FRONTEND_SHA256=$frontend_sha
CLOAKBROWSER_AUTO_UPDATE=$CLOAKBROWSER_AUTO_UPDATE
CBROWSER_ENGINE_BUILD=$CBROWSER_ENGINE_BUILD
CBROWSER_ENGINE_VERSION=$CBROWSER_ENGINE_VERSION
CBROWSER_ENGINE_BINARY_SHA256=$CBROWSER_ENGINE_BINARY_SHA256
CBROWSER_STREAM_ON_DEMAND=${CBROWSER_STREAM_ON_DEMAND:-1}
CBROWSER_IDLE_SLEEP=${CBROWSER_IDLE_SLEEP:-1}
CBROWSER_IDLE_SLEEP_THRESHOLD=${CBROWSER_IDLE_SLEEP_THRESHOLD:-900}
CBROWSER_STREAM_IDLE_GRACE_SEC=${CBROWSER_STREAM_IDLE_GRACE_SEC:-30}
CBROWSER_WAKE_TIMEOUT_SEC=${CBROWSER_WAKE_TIMEOUT_SEC:-45}
ENV

  local created_at database_backup_json engine_json
  created_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  if [ -n "$DATABASE_BACKUP_PATH" ]; then
    database_backup_json="\"$DATABASE_BACKUP_PATH\""
  else
    database_backup_json=null
  fi
  engine_json="$(PYTHONPATH="$ROOT/src/backend${PYTHONPATH:+:$PYTHONPATH}" "$NET_CONFIG_PY" -c '
import json, os
print(json.dumps({
    "cloakbrowser_package": os.environ.get("CBROWSER_CLOAKBROWSER_PACKAGE", ""),
    "platform_tag": os.environ.get("CBROWSER_ENGINE_PLATFORM", ""),
    "engine_build": os.environ.get("CBROWSER_ENGINE_BUILD", ""),
    "archive_sha256": os.environ.get("CBROWSER_ENGINE_ARCHIVE_SHA256", ""),
    "binary_sha256": os.environ.get("CBROWSER_ENGINE_BINARY_SHA256", "") or None,
    "integrity_mechanism": os.environ.get("CBROWSER_ENGINE_INTEGRITY_MECHANISM", ""),
    "trust_source": os.environ.get("CBROWSER_ENGINE_TRUST_SOURCE", ""),
    "auto_update_disabled": True,
}))
')"
  engine_json="${engine_json:-null}"
  cat <<JSON | atomic_write "$RELEASES_DIR/$release_id.json"
{
  "release_id": "$release_id",
  "created_at": "$created_at",
  "images": {
    "api": "$api_id",
    "gateway": "$gateway_id",
    "network_policy": "$network_policy_id",
    "supervisor": "$supervisor_id",
    "browser": "$browser_id",
    "stream": "$stream_id",
    "caddy": "$caddy_id"
  },
  "engine": $engine_json,
  "compose_sha256": "$compose_sha",
  "caddyfile_sha256": "$caddyfile_sha",
  "frontend_sha256": "$frontend_sha",
  "migration_version": "$migration",
  "database_backup": $database_backup_json,
  "capabilities": {"readiness": true, "reconcile_all": true},
  "instance": {"project": "$PROJECT", "prefix": "$PREFIX", "https_port": $HTTPS_PORT, "instance_id": "$CBROWSER_INSTANCE_ID", "media_subnet_pool": "$CBROWSER_MEDIA_SUBNET_POOL", "edge_subnet": "$CBROWSER_EDGE_SUBNET"},
  "storage_volumes": {"db": "$(db_volume_name)", "data": "$(data_volume_name)", "fonts": "$(fonts_volume_name)", "runtime": "$(runtime_volume_name)"}
}
JSON
}

cmd_deploy() {
  local mode=local manifest=
  if [ "${1:-}" = --images ] && [ "$#" -ge 2 ] && [ "$#" -le 3 ]; then
    mode="$2"
    manifest="${3:-}"
  elif [ "$#" -ne 0 ]; then
    echo "usage: $0 deploy [--images local|registry [manifest]]" >&2
    return 2
  fi
  case "$mode" in
    local) manifest="${manifest:-$ROOT/.scratch/images.json}" ;;
    registry) manifest="${manifest:-$ROOT/images.json}" ;;
    *) echo "Unknown image source: $mode" >&2; return 2 ;;
  esac
  check_prerequisites
  check_engine_artifact_preflight
  derive_instance_identity
  align_checkout_root
  # t080: the host data root remains the instance-identity anchor (its
  # existence is what derive_instance_identity's same-directory reuse
  # checks); only the empty root is created here — all data lives in
  # the named volumes, never in this directory.
  mkdir -p "$DATA_ROOT"
  check_prefix_conflict
  check_edge_subnet_conflict

  local release_id="${CBROWSER_RELEASE_ID:-}"
  if [ -z "$release_id" ]; then
    local short_sha
    short_sha="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo nogit)"
    release_id="$(date +%Y%m%d%H%M%S)-$short_sha"
  fi
  if [ -e "$RELEASES_DIR/$release_id.json" ]; then
    echo "Refusing to overwrite existing release '$release_id' (releases are immutable); pick a new CBROWSER_RELEASE_ID." >&2
    exit 1
  fi

  load_release_images "$mode" "$manifest"
  if ! docker run --rm --network none --read-only --entrypoint /bin/sh \
    "$CADDY_IMAGE_ID" -c 'test -s /var/www/html/index.html'; then
    echo "Caddy image is missing the bundled frontend: $CADDY_IMAGE_ID" >&2
    return 1
  fi
  check_database_schema_generation "$API_IMAGE_ID"
  check_engine_cache_in_volume "$API_IMAGE_ID"
  check_legacy_host_database
  check_legacy_host_storage
  backup_database "$API_IMAGE_ID"

  ensure_internal_secrets
  init_storage_volumes "$API_IMAGE_ID"
  seed_release_fonts

  # t054: render the Caddyfile for the deploy port (the only network
  # configuration step) and export the derived trusted proxy CIDRs
  # (the edge subnet) for API + Gateway. No bind host: loopback only.
  # t080: render into a scratch directory; the rendered file is
  # fingerprinted (CADDYFILE_SHA256 from the render output) and copied
  # into the data volume's network subtree — Caddy reads it from there.
  local rendered_network_dir
  rendered_network_dir="$(mktemp -d)"
  eval "$(network_config render --network-dir "$rendered_network_dir" --https-port "$HTTPS_PORT")"
  copy_into_data_volume "$API_IMAGE_ID" "$rendered_network_dir/Caddyfile" "network"
  rm -rf "$rendered_network_dir"
  export CBROWSER_HTTPS_PORT="$HTTPS_PORT"
  export CBROWSER_TRUSTED_PROXY_CIDRS="$CBROWSER_EDGE_SUBNET"

  record_release "$release_id"
  deploy_up_and_verify "$release_id"
  wait_for_font_adoption "$RELEASES_DIR/$release_id.env"
  activate_release "$release_id"

  echo "Release $release_id deployed and readiness-verified."
  echo "  URL: https://127.0.0.1:$HTTPS_PORT"
  echo "  Manifest: $RELEASES_DIR/$release_id.json"
  echo "  Admin password: stored at $SECRETS_DIR/admin_password (value never printed)"
}

owned_media_acl_bridges() {
  local ids id bridge
  ids="$(docker network ls -q \
    --filter "label=com.cbrowser.instance-id=$CBROWSER_INSTANCE_ID" \
    --filter "label=com.cbrowser.media-spec")" || return 1
  while IFS= read -r id; do
    [ -n "$id" ] || continue
    bridge="$(docker network inspect --format '{{index .Options "com.docker.network.bridge.name"}}' "$id")" || return 1
    if [[ "$bridge" =~ ^cm[a-f0-9]{13}$ ]]; then
      printf '%s\n' "$bridge"
    fi
  done <<< "$ids"
}

retire_replaced_media_acls() {
  local previous_manifest="$1" previous_bridges="$2"
  [ -n "$previous_bridges" ] || return 0
  local current_bridges helper bridge
  current_bridges="$(owned_media_acl_bridges)" || return 1
  helper="$(manifest_field "$previous_manifest" supervisor)" || return 1
  [[ "$helper" =~ ^sha256:[a-f0-9]{64}$ ]] || return 1
  while IFS= read -r bridge; do
    if ! grep -Fxq -- "$bridge" <<< "$current_bridges"; then
      docker run --rm --pull=never --network host --read-only \
        --cap-drop ALL --cap-add NET_ADMIN --security-opt no-new-privileges \
        --entrypoint python3 "$helper" -m cbrowser.supervisor.media_egress remove "$bridge" || return 1
    fi
  done <<< "$previous_bridges"
}

cmd_rollback() {
  local target="${1:-}"
  if [ -z "$target" ]; then
    target="$(read_pointer "$POINTER_FILE" previous)"
  fi
  if [ -z "$target" ]; then
    echo "No rollback target: no previous release recorded." >&2
    exit 1
  fi
  local target_manifest="$RELEASES_DIR/$target.json" target_env="$RELEASES_DIR/$target.env"
  if [ ! -f "$target_manifest" ] || [ ! -f "$target_env" ]; then
    echo "Rollback target release '$target' is incomplete (manifest/env missing)." >&2
    exit 1
  fi
  # From here on, everything (conflict check, compose interpolation,
  # data root, secrets) uses the target release's recorded identity.
  load_release_identity "$target_env"
  check_engine_artifact_preflight
  # AC-002 (t035): fail closed before anything changes when the live
  # database belongs to the retired schema generation.  The stamp is read
  # inside the target release's API image.
  local target_api
  target_api="$(sed -n 's/^CBROWSER_API_IMAGE=//p' "$target_env")"
  if [ -z "$target_api" ]; then
    echo "Refusing rollback: CBROWSER_API_IMAGE missing from target release env." >&2
    exit 1
  fi
  check_database_schema_generation "$target_api"
  check_engine_cache_in_volume "$target_api"
  local current
  current="$(read_pointer "$POINTER_FILE")"
  if [ -z "$current" ] || [ ! -f "$RELEASES_DIR/$current.json" ]; then
    echo "No current release recorded; nothing to roll back from." >&2
    exit 1
  fi
  if [ "$target" = "$current" ]; then
    echo "Rollback target '$target' is already the current release." >&2
    exit 1
  fi
  # Refuse BEFORE changing anything when the target cannot be verified
  # by the current acceptance contract, or belongs to a different
  # (retired) schema generation (t035 AC-002).
  if ! grep -q '"readiness": true' "$target_manifest"; then
    echo "Refusing rollback to '$target': release does not offer the readiness capability required for acceptance." >&2
    exit 1
  fi
  local target_migration chain
  target_migration="$(manifest_field "$target_manifest" migration_version)"
  if [ -z "$target_migration" ]; then
    echo "Refusing rollback: migration version missing from target release manifest." >&2
    exit 1
  fi
  # The rollback floor is decided by the Alembic revision chain, not by
  # lexical string comparison.  Only a release whose migration head is a
  # member of the shipped chain (the current schema generation, rooted at
  # the t035 baseline) may be a rollback target.  A release built from the
  # retired 0001-0009 chain is refused here, before any container is
  # started or pointer moved; cross-generation rollback has no
  # ALLOWED_ORIGINS compat and must rebuild the data directory instead.
  chain="$(current_revision_chain)"
  if ! grep -qxF "$target_migration" <<< "$chain"; then
    echo "Refusing rollback to '$target': its migration head '$target_migration' is not in the current Alembic revision chain (baseline $BASELINE_REVISION)." >&2
    echo "Releases from the retired 0001-0009 schema generation cannot be rollback targets; rebuild the data directory from scratch instead." >&2
    exit 1
  fi
  # P1-C: no downgrade — the target head must equal the live database
  # stamp read right now (read-only, before any change).  A stale
  # same-generation head (target in chain but older than the stamped head)
  # and a retired-generation release are both refused here.  An old t042
  # release that would need the deleted ALLOWED_ORIGINS is refused by this
  # equality (its head cannot equal a current-generation stamp); no compat
  # is provided — rebuild the data directory instead.  An absent/unstamped
  # database is left to API startup (fresh install path).
  local live_stamp
  if ! live_stamp="$(current_db_stamp "$target_api")"; then
    exit 1
  fi
  if [ -n "$live_stamp" ] && [ "$target_migration" != "$live_stamp" ]; then
    echo "Refusing rollback to '$target': target migration head '$target_migration' != live database stamp '$live_stamp'; no downgrade migration exists." >&2
    echo "Rebuild the data directory from scratch instead; no ALLOWED_ORIGINS compat is provided." >&2
    exit 1
  fi
  # Rollback consumes compose_sha256: the working-tree compose.yaml must
  # still match the target release's fingerprint.  Deploying old images
  # with a new compose file would be a mixed, unaccepted configuration, so
  # refuse before anything changes instead of silently mixing generations.
  local target_compose current_compose
  target_compose="$(manifest_field "$target_manifest" compose_sha256)"
  if [ -z "$target_compose" ]; then
    echo "Refusing rollback: compose_sha256 missing from target release manifest." >&2
    exit 1
  fi
  current_compose="$(sha256_of_file "$ROOT/compose.yaml")"
  if [ "$target_compose" != "$current_compose" ]; then
    echo "Refusing rollback to '$target': working-tree compose.yaml (sha256 $current_compose) != target compose_sha256 ($target_compose); old images with a new compose file would be mixed." >&2
    exit 1
  fi

  check_prefix_conflict
  check_edge_subnet_conflict
  # t054: rollback re-renders the Caddyfile from the TARGET release's
  # recorded port and verifies it against the target manifest's
  # caddyfile_sha256 before anything starts: a rollback must serve the
  # target's edge, not the current release's. This runs after the
  # conflict checks so a refused rollback leaves the disk untouched.
  # t054 R1 f002: render into a scratch directory first and only move
  # the file into $DATA_ROOT/network after the sha matches — rendering
  # straight into the live directory rewrote the Caddyfile even when
  # the sha check then refused the rollback.
  local target_caddy_sha rendered_caddy_sha tmp_network_dir
  target_caddy_sha="$(manifest_field "$target_manifest" caddyfile_sha256)"
  if [ -z "$target_caddy_sha" ]; then
    echo "Refusing rollback: caddyfile_sha256 missing from target release manifest." >&2
    exit 1
  fi
  tmp_network_dir="$(mktemp -d)"
  eval "$(network_config render --network-dir "$tmp_network_dir" --https-port "$HTTPS_PORT")"
  rendered_caddy_sha="$CADDYFILE_SHA256"
  if [ "$rendered_caddy_sha" != "$target_caddy_sha" ]; then
    rm -rf "$tmp_network_dir"
    echo "Refusing rollback: re-rendered Caddyfile sha256 $rendered_caddy_sha != target manifest caddyfile_sha256 $target_caddy_sha." >&2
    exit 1
  fi
  # t080: the validated Caddyfile is copied into the data volume's
  # network subtree (Caddy's only source), not a host data root.
  copy_into_data_volume "$target_api" "$tmp_network_dir/Caddyfile" "network"
  rm -rf "$tmp_network_dir"

  local previous_bridges
  previous_bridges="$(owned_media_acl_bridges)"
  deploy_up_and_verify "$target"
  activate_release "$target"
  # A legacy Supervisor can replace newer bridges without knowing about
  # their ACL tables. Retire only captured tables whose bridge is now gone.
  if ! retire_replaced_media_acls "$RELEASES_DIR/$current.json" "$previous_bridges"; then
    echo "Some retired media ACLs could not be cleaned up." >&2
  fi
  echo "Rolled back to release $target and readiness-verified."
  echo "  Manifest: $target_manifest"
}

cmd_restore() {
  # restore <backup-file> : stop the stack and copy a backup back into the
  # database volume (stale -wal/-shm removed first by db_restore.py).
  # The backup file itself is never deleted.  The user re-deploys
  # afterwards to start the stack against the restored database.
  local backup_file="${1:-}"
  if [ -z "$backup_file" ]; then
    echo "usage: $0 restore <backup-file>" >&2
    exit 2
  fi
  if [ ! -f "$backup_file" ]; then
    echo "Restore backup '$backup_file' does not exist." >&2
    exit 1
  fi
  local current
  current="$(read_pointer "$POINTER_FILE")"
  if [ -z "$current" ] || [ ! -f "$RELEASES_DIR/$current.env" ]; then
    echo "No current release recorded; deploy once first so an API image exists to run the restore." >&2
    exit 1
  fi
  # The restore runs against the current release's identity (its prefix
  # names the database volume, its API image runs the restore container).
  load_release_identity "$RELEASES_DIR/$current.env"
  local api_image
  api_image="$(sed -n 's/^CBROWSER_API_IMAGE=//p' "$RELEASES_DIR/$current.env")"
  if [ -z "$api_image" ]; then
    echo "Refusing restore: CBROWSER_API_IMAGE missing from current release env." >&2
    exit 1
  fi
  compose_with "$RELEASES_DIR/$current.env" down
  local backup_abs backup_name
  backup_abs="$(cd "$(dirname "$backup_file")" && pwd)/$(basename "$backup_file")"
  backup_name="$(basename "$backup_file")"
  docker run --rm \
    -v "$(db_volume_name):/db" \
    -v "$(dirname "$backup_abs"):/backup:ro" \
    -v "$ROOT/scripts:/scripts:ro" \
    "$api_image" python3 /scripts/db_restore.py \
    --backup "/backup/$backup_name" --db /db/cbrowser.db
  echo "Database restored from $backup_file into volume $(db_volume_name)."
  echo "Re-deploy to start the stack against the restored database."
}

cmd_env_backup() {
  # env-backup [point-dir] : see the header.  Runs restore_point.py in a
  # throwaway API container with the database volume, the data root
  # (mounted at /data, the API container's own view, so recorded
  # user_data_dir values resolve) and the scripts directory mounted.
  local current api_image point_dir point_name
  current="$(read_pointer "$POINTER_FILE")"
  if [ -z "$current" ] || [ ! -f "$RELEASES_DIR/$current.env" ]; then
    echo "No current release recorded; deploy once first so an API image exists to run the backup." >&2
    exit 1
  fi
  load_release_identity "$RELEASES_DIR/$current.env"
  api_image="$(sed -n 's/^CBROWSER_API_IMAGE=//p' "$RELEASES_DIR/$current.env")"
  if [ -z "$api_image" ]; then
    echo "Refusing env-backup: CBROWSER_API_IMAGE missing from current release env." >&2
    exit 1
  fi
  point_dir="${1:-$ROOT/data/backups/restore-points/point-$(date +%Y%m%dT%H%M%S)}"
  mkdir -p "$(dirname "$point_dir")"
  point_name="$(basename "$point_dir")"
  docker run --rm \
    -v "$(db_volume_name):/db" \
    -v "$(data_volume_name):/data" \
    -v "$SECRETS_DIR:/secrets:ro" \
    -v "$(dirname "$point_dir"):/points" \
    -v "$ROOT/scripts:/scripts:ro" \
    "$api_image" python3 /scripts/restore_point.py create \
      --db /db/cbrowser.db --data-root /data \
      --out "/points/$point_name" --secrets-dir /secrets --label deploy.sh
  echo "Restore point written to $point_dir."
}

cmd_env_restore() {
  # env-restore <point-dir> : see the header.  The stack is stopped
  # first (the restore tool's precondition, same as cmd_restore); the
  # switch journal lives in the data root so an interrupted switch is
  # rolled back by the next invocation before anything else happens.
  local point_dir="${1:-}"
  if [ -z "$point_dir" ]; then
    echo "usage: $0 env-restore <point-dir>" >&2
    exit 2
  fi
  if [ ! -f "$point_dir/manifest.json" ]; then
    echo "Restore point '$point_dir' does not exist or has no manifest.json." >&2
    exit 1
  fi
  local current api_image point_abs point_name
  current="$(read_pointer "$POINTER_FILE")"
  if [ -z "$current" ] || [ ! -f "$RELEASES_DIR/$current.env" ]; then
    echo "No current release recorded; deploy once first so an API image exists to run the restore." >&2
    exit 1
  fi
  load_release_identity "$RELEASES_DIR/$current.env"
  api_image="$(sed -n 's/^CBROWSER_API_IMAGE=//p' "$RELEASES_DIR/$current.env")"
  if [ -z "$api_image" ]; then
    echo "Refusing env-restore: CBROWSER_API_IMAGE missing from current release env." >&2
    exit 1
  fi
  compose_with "$RELEASES_DIR/$current.env" down
  point_abs="$(cd "$point_dir" && pwd)"
  point_name="$(basename "$point_abs")"
  docker run --rm \
    -v "$(db_volume_name):/db" \
    -v "$(data_volume_name):/data" \
    -v "$(dirname "$point_abs"):/points:ro" \
    -v "$ROOT/scripts:/scripts:ro" \
    "$api_image" python3 /scripts/restore_point.py restore \
      --point "/points/$point_name" --db /db/cbrowser.db \
      --data-root /data --journal /data/restore-journal.json
  echo "Environment restored from $point_dir into volumes $(db_volume_name) and $(data_volume_name)."
  echo "Re-deploy to start the stack against the restored environment."
}

cmd_status() {
  local current previous
  current="$(read_pointer "$POINTER_FILE")"
  previous="$(read_pointer "$POINTER_FILE" previous)"
  echo "current: ${current:-<none>}"
  echo "previous: ${previous:-<none>}"
  if [ -n "$current" ] && [ -f "$RELEASES_DIR/$current.json" ]; then
    echo "manifest: $RELEASES_DIR/$current.json"
  fi
}

case "$COMMAND" in
  deploy) cmd_deploy "$@" ;;
  rollback) cmd_rollback "$@" ;;
  restore) cmd_restore "$@" ;;
  env-backup) cmd_env_backup "$@" ;;
  env-restore) cmd_env_restore "$@" ;;
  status) cmd_status ;;
  *) echo "usage: $0 [deploy|rollback [release_id]|restore <backup-file>|env-backup [point-dir]|env-restore <point-dir>|status]" >&2; exit 2 ;;
esac
