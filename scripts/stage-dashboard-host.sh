#!/usr/bin/env bash
# Stage the qualified application and an inactive service only, never TLS/HBA,
# PostgreSQL roles, dashboard credentials, scheduled workflows, or live controls.
set -euo pipefail
umask 077
export LC_ALL=C
test "$EUID" = 0
test "$#" = 1
stage=$1
[[ "$stage" =~ ^/opt/\.careerops-dashboard-stage\.[a-zA-Z0-9]{8}$ ]]
test -d "$stage" && test ! -L "$stage"
test "$(stat -c %u "$stage")" = 0
test -z "$(find "$stage" -xdev \( -type l -o ! -user root -o -perm /022 \) -print -quit)"
test -f "$stage/.careerops-revision"
rev=$(cat "$stage/.careerops-revision")
[[ "$rev" =~ ^[a-f0-9]{40}$ ]]
APP=/opt/careerops-dashboard
CONF=/etc/careerops/dashboard
UNIT=/etc/systemd/system/careerops-dashboard.service
SOURCE=/home/careerops/apps/CareerOps
BASE=32a62650af363b12c636d43ba44c45923f3ecce3
test "$(runuser -u careerops -- git -C "$SOURCE" rev-parse HEAD)" = "$BASE"
test -z "$(runuser -u careerops -- git -C "$SOURCE" status --porcelain)"
for path in "$APP" "$CONF" "$UNIT"; do test ! -e "$path" && test ! -L "$path"; done
if getent passwd careerops-dashboard >/dev/null || getent group careerops-dashboard >/dev/null; then
    echo 'REFUS: identite systeme existante; reconcilier sans ecraser' >&2
    exit 1
fi
test -z "$(ss -H -ltn 'sport = :8765')"
failed=$(systemctl --failed --no-pager --plain --no-legend | awk 'NF{print $1}')
if [[ -n "$failed" && "$failed" != cloud-init.service ]]; then
    echo 'REFUS: autres unites systemd en echec a analyser' >&2
    exit 1
fi
if [[ "$failed" = cloud-init.service ]]; then
    echo 'RESERVE CONSERVEE: cloud-init.service en echec, aucun changement reseau'
fi
systemctl is-active --quiet docker.service
cd "$SOURCE"
dc=(docker compose -p careerops)
db() {
    local name=$1 q=$2
    "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d "$name" -c "BEGIN READ ONLY; $q; COMMIT;"
}
verify_controls() {
    test "$(db careerops 'SELECT array_agg(version ORDER BY version)::text FROM careerops.schema_migrations;')" = '{1,2,3,4}'
    test "$(db careerops 'SELECT array_agg(version ORDER BY version)::text FROM careerops.cv_documents WHERE approved;')" = '{1,2,3}'
    test "$(db careerops 'SELECT count(*) FROM careerops.tenants;')" = 1
    test "$(db careerops "SELECT count(*) FROM careerops.tenants WHERE mode='simulation' AND emergency_stop AND NOT live_consent AND daily_limit=10;")" = 1
    test "$(db careerops "SELECT careerops.simulation_status(id)->>'applications_sent' FROM careerops.tenants;")" = 0
    test "$(db n8n "SELECT count(*) FROM workflow_entity WHERE name='WF00 - CareerOps Infrastructure Smoke Test';")" = 1
    test "$(db n8n "SELECT count(*) FROM workflow_entity w WHERE name<>'WF00 - CareerOps Infrastructure Smoke Test' AND (coalesce((to_jsonb(w)->>'active')::boolean,false) OR nullif(to_jsonb(w)->>'activeVersionId','') IS NOT NULL);")" = 0
    test "$(db careerops "SELECT count(*) FROM pg_roles WHERE rolname='careerops_status_reader';")" = 0
    test "$(db careerops "SELECT (to_regprocedure('careerops.operator_simulation_status()') IS NOT NULL)::text;")" = false
    test "$(db careerops 'SHOW ssl;')" = off
    curl -fsS http://127.0.0.1:5678/healthz/readiness
}
verify_controls
printf '\nPASS: baseline, V3, stop, zero envoi, aucune identite DB, TLS inchange\n'
pg=$("${dc[@]}" ps -q postgres)
test -n "$pg"
test "$(docker network inspect careerops_database --format '{{.Internal}}')" = true
bindings=$(docker inspect "$pg" --format '{{json .NetworkSettings.Ports}}')
python3 - "$bindings" <<'PY'
import json,sys
assert not any((json.loads(sys.argv[1]) or {}).values()), "PostgreSQL port published"
PY
addr=$(docker inspect "$pg" --format '{{with index .NetworkSettings.Networks "careerops_database"}}{{.IPAddress}}{{end}}')
# Generate unit BEFORE host installation. The app code is from a pinned archive.
PYTHONPATH="$stage" /usr/bin/python3 -P -s -m careerops.dashboard_unit --db-address "$addr" > "$stage/careerops-dashboard.service"
# No unattended upgrades/removals, no apt update, and no service restarts.
if ! /usr/bin/python3 -c 'import psycopg2' >/dev/null 2>&1; then
    candidate=$(apt-cache policy python3-psycopg2 | awk '/Candidate:/{if (++n == 1) v=$2} END{if(n==1) print v; else exit 1}')
    [[ -n "$candidate" && "$candidate" != '(none)' && "$candidate" =~ ^[0-9A-Za-z.+:~_-]+$ ]]
    plan=$(apt-get -s --no-install-recommends --no-upgrade --no-remove install "python3-psycopg2=$candidate")
    printf '%s\n' "$plan"
    grep -Eq '^0 upgraded, [12] newly installed, 0 to remove and [0-9]+ not upgraded\.$' <<< "$plan"
    packages=$(awk '$1=="Inst"{print $2}' <<< "$plan" | sort)
    if [[ "$packages" != python3-psycopg2 && "$packages" != $'libpq5\npython3-psycopg2' ]]; then
        echo 'REFUS: plan apt hors des deux dependances attendues' >&2
        exit 1
    fi
    echo 'PASS: plan apt sans mise a niveau ni suppression'
    DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get -y --no-install-recommends --no-upgrade --no-remove install "python3-psycopg2=$candidate"
fi
/usr/bin/python3 -c 'import psycopg2; print("PASS: psycopg2 present")'
# Additive OS changes only. On partial failure retain inactive files for review;
# never overwrite existing installations and never remove another account.
useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin careerops-dashboard
test "$(passwd -S careerops-dashboard | awk '{print $2}')" = L
install -d -o root -g root -m 0700 "$CONF"
chmod -R a+rX,go-w "$stage"
systemd-analyze verify "$stage/careerops-dashboard.service"
mv -T "$stage" "$APP"
install -o root -g root -m 0644 "$APP/careerops-dashboard.service" "$UNIT"
systemctl daemon-reload
test "$(systemctl show careerops-dashboard.service -p LoadState --value)" = loaded
test "$(systemctl show careerops-dashboard.service -p ActiveState --value)" = inactive
test "$(systemctl show careerops-dashboard.service -p UnitFileState --value)" = disabled
test ! -e "$CONF/activation-approved"
test -z "$(find "$CONF" -mindepth 1 -print -quit)"
test -z "$(ss -H -ltn 'sport = :8765')"
runuser -u careerops-dashboard -- env PYTHONPATH="$APP" PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -P -s -c 'import psycopg2; import careerops.dashboard_service'
verify_controls
printf '\nPASS: code qualifie %s installe, unite chargee MAIS INACTIVE ET DESACTIVEE\n' "$rev"
echo 'PASS: dependance, compte non interactif, aucune credential, aucun LOGIN DB, aucun TLS/HBA modifie, aucun workflow active'
