#!/usr/bin/env bash
# Restore only into a NEW, isolated Compose project. Never starts n8n.
set -euo pipefail
umask 077
if [[ $# != 4 ]]; then echo "Usage: bash scripts/restore-new.sh BACKUP.age AGE_IDENTITY NEW_PROJECT PRIVATE_ENV_PATH" >&2; exit 2; fi
backup=$1
identity=$2
project=$3
envpath=$4
[[ "$project" =~ ^careerops-restore-[a-z0-9][a-z0-9-]*$ && ! -e "$envpath" ]] || { echo "Use a fresh careerops-restore-* project and unused private env path" >&2; exit 1; }
[[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$project")" && -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$project")" ]] || { echo "Restore project already has state; refusing" >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
age -d -i "$identity" "$backup" > "$work/bundle.tar"
python3 - "$work" <<'PY'
import pathlib, sys, tarfile
p = pathlib.Path(sys.argv[1])
expected = {"config.env", "n8n.dump", "n8n-data.tar"}
with tarfile.open(p / "bundle.tar") as archive:
    members = archive.getmembers()
    names = {m.name for m in members}
    if names not in (expected, expected | {"careerops.dump"}) or len(members) != len(names) or not all(m.isfile() for m in members):
        raise SystemExit("Unexpected backup members")
    archive.extractall(p, filter="data")
# Validate inner archive without extracting on host. Reject links and special files.
with tarfile.open(p / "n8n-data.tar") as archive:
    for m in archive:
        path = pathlib.PurePosixPath(m.name)
        if path.is_absolute() or ".." in path.parts or not (m.isfile() or m.isdir()):
            raise SystemExit("Unsafe n8n archive member")
PY
(set -o noclobber; cat "$work/config.env" > "$envpath")
dc=(docker compose --env-file "$envpath" -p "$project")
"${dc[@]}" up -d --no-build --pull never --wait postgres
"${dc[@]}" exec -T postgres pg_restore -U postgres -d n8n --exit-on-error < "$work/n8n.dump"
"${dc[@]}" run --rm --no-deps --pull never -T --entrypoint tar n8n -C /home/node/.n8n -xf - < "$work/n8n-data.tar"
if [[ -f "$work/careerops.dump" ]]; then
  bash scripts/provision-business.sh "$project" --empty "$envpath"
  # pg_dump contains function ACLs but does not contain global roles.
  # Create only the disabled role in this NEW cluster. Never restore LOGIN
  # or the original credential, including when restoring a newer archive.
  "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'CREATE ROLE careerops_status_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;'
  "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'CREATE ROLE careerops_n8n_status_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;'
  "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'CREATE ROLE careerops_review_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;'
  "${dc[@]}" exec -T postgres pg_restore -U postgres -d careerops --exit-on-error < "$work/careerops.dump"
  # pg_restore without --create does not restore database-level ACLs.
  # Recover CONNECT only when the restored wrapper and its grant exist;
  # old archives keep the placeholder identity disconnected. LOGIN stays off.
  "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops <<'SQL'
DO $restore_status_acl$
BEGIN
 IF to_regprocedure('careerops.operator_simulation_status()') IS NOT NULL THEN
   IF NOT has_function_privilege('careerops_status_reader','careerops.operator_simulation_status()','EXECUTE')
      OR NOT has_schema_privilege('careerops_status_reader','careerops','USAGE') THEN
     RAISE EXCEPTION 'Missing restored status reader ACL';
   END IF;
   GRANT CONNECT ON DATABASE careerops TO careerops_status_reader;
 END IF;
 IF to_regprocedure('careerops.operator_dashboard_activity()') IS NOT NULL THEN
   IF to_regprocedure('careerops.operator_simulation_status()') IS NULL
      OR NOT has_function_privilege('careerops_status_reader','careerops.operator_dashboard_activity()','EXECUTE')
      OR has_function_privilege('careerops_status_reader','careerops.operator_dashboard_activity()','EXECUTE WITH GRANT OPTION')
      OR has_function_privilege('careerops_runtime','careerops.operator_dashboard_activity()','EXECUTE')
      OR NOT EXISTS(SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('careerops.operator_dashboard_activity()')
          AND p.proowner='careerops_owner'::regrole AND p.prosecdef AND p.provolatile='s' AND p.prorettype='jsonb'::regtype
          AND cardinality(p.proconfig)=1 AND replace(p.proconfig[1],' ','')='search_path=pg_catalog,careerops')
      OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='careerops'
          AND c.relkind IN ('r','p','v','m','f') AND has_table_privilege('careerops_status_reader',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
      OR EXISTS(SELECT 1 FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace WHERE n.nspname='careerops'
          AND f.oid NOT IN (to_regprocedure('careerops.operator_simulation_status()'),to_regprocedure('careerops.operator_dashboard_activity()'))
          AND has_function_privilege('careerops_status_reader',f.oid,'EXECUTE')) THEN
     RAISE EXCEPTION 'Missing or unsafe restored dashboard activity ACL';
   END IF;
 END IF;
 -- Old archives have no bridge ACL; the placeholder stays disconnected.
 IF to_regprocedure('careerops.operator_simulation_status()') IS NOT NULL AND
    EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) a
       WHERE p.oid=to_regprocedure('careerops.operator_simulation_status()')
       AND a.grantee='careerops_n8n_status_reader'::regrole AND a.privilege_type='EXECUTE') THEN
   IF NOT has_schema_privilege('careerops_n8n_status_reader','careerops','USAGE')
      OR has_function_privilege('careerops_n8n_status_reader','careerops.operator_simulation_status()','EXECUTE WITH GRANT OPTION')
      OR NOT has_function_privilege('careerops_n8n_status_reader','careerops.operator_simulation_status()','EXECUTE')
      OR NOT EXISTS(SELECT 1 FROM pg_proc p
         WHERE p.oid=to_regprocedure('careerops.operator_simulation_status()')
         AND p.proowner='careerops_owner'::regrole AND p.prosecdef AND p.provolatile='s'
         AND p.prorettype='jsonb'::regtype AND p.pronargs=0
         AND cardinality(p.proconfig)=1 AND replace(p.proconfig[1],' ','')='search_path=pg_catalog,careerops')
   THEN RAISE EXCEPTION 'Missing or unsafe restored bridge status ACL'; END IF;
   GRANT CONNECT ON DATABASE careerops TO careerops_n8n_status_reader;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.member,m.roleid)
     WHERE r.rolname='careerops_n8n_status_reader')
 OR has_database_privilege('careerops_n8n_status_reader','careerops','CREATE')
 OR has_schema_privilege('careerops_n8n_status_reader','careerops','CREATE')
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='careerops' AND c.relkind IN ('r','p','v','m','f')
       AND has_table_privilege('careerops_n8n_status_reader',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
 OR EXISTS(SELECT 1 FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
     WHERE n.nspname='careerops' AND f.oid IS DISTINCT FROM to_regprocedure('careerops.operator_simulation_status()')
       AND has_function_privilege('careerops_n8n_status_reader',f.oid,'EXECUTE'))
 THEN RAISE EXCEPTION 'Unsafe restored bridge reader privileges'; END IF;
END;
$restore_status_acl$;
-- Same relation-kind guards as provisioning; no privilege checks on indexes.
DO $restore_review_acl$
DECLARE t uuid;
        n integer;
        names text[] := ARRAY['operator_review_status','operator_review_profile','operator_review_document'];
        funcs text[] := ARRAY['simulation_status','approved_profile','approved_cv_document'];
        wrapper_oid oid;
BEGIN
 SELECT count(*) INTO n FROM pg_proc p JOIN pg_namespace ns ON ns.oid=p.pronamespace
 WHERE ns.nspname='careerops' AND p.proname=ANY(names);
 IF n=0 THEN
   IF has_database_privilege('careerops_review_reader','careerops','CONNECT,CREATE,TEMP')
      OR has_schema_privilege('careerops_review_reader','careerops','USAGE,CREATE')
      OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace
          WHERE ns.nspname='careerops'
          AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN
            has_table_privilege('careerops_review_reader',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
            ELSE false END)
      OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace ns ON ns.oid=c.relnamespace
          WHERE ns.nspname='careerops'
          AND CASE WHEN c.relkind='S' THEN
            has_sequence_privilege('careerops_review_reader',c.oid,'USAGE,SELECT,UPDATE')
            ELSE false END)
      OR EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace ns ON ns.oid=p.pronamespace
          WHERE ns.nspname='careerops' AND has_function_privilege('careerops_review_reader',p.oid,'EXECUTE'))
   THEN RAISE EXCEPTION 'Unsafe review reader ACL without wrappers'; END IF;
   RETURN;
 END IF;
 IF n<>3 THEN RAISE EXCEPTION 'Partial review wrappers'; END IF;
 SELECT tenant.id INTO STRICT t FROM careerops.tenants tenant
 JOIN pg_proc p ON p.oid=to_regprocedure('careerops.operator_simulation_status()')
 AND p.proowner='careerops_owner'::regrole AND p.prosecdef AND p.provolatile='s'
 AND p.prorettype='jsonb'::regtype AND p.pronargs=0
 AND cardinality(p.proconfig)=1 AND replace(p.proconfig[1],' ','')='search_path=pg_catalog,careerops'
 AND p.prosrc=format('SELECT careerops.simulation_status(%L::uuid)',tenant.id::text);
 GRANT CONNECT ON DATABASE careerops TO careerops_review_reader;
 FOR i IN 1..3 LOOP
   wrapper_oid:=to_regprocedure(format('careerops.%I()',names[i]));
   IF NOT EXISTS(SELECT 1 FROM pg_proc p WHERE p.oid=wrapper_oid
       AND p.proowner='careerops_owner'::regrole AND p.prosecdef AND p.provolatile='s'
       AND p.prorettype='jsonb'::regtype AND p.pronargs=0
       AND cardinality(p.proconfig)=1 AND replace(p.proconfig[1],' ','')='search_path=pg_catalog,careerops'
       AND p.prosrc=format('SELECT careerops.%I(%L::uuid)',funcs[i],t::text))
      OR NOT has_function_privilege('careerops_review_reader',wrapper_oid,'EXECUTE')
      OR EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) a
                WHERE p.oid=wrapper_oid AND (a.grantee NOT IN ('careerops_owner'::regrole,'careerops_review_reader'::regrole)
                  OR (a.grantee='careerops_review_reader'::regrole AND a.is_grantable)))
      OR has_function_privilege('careerops_status_reader',wrapper_oid,'EXECUTE')
      OR has_function_privilege('careerops_n8n_status_reader',wrapper_oid,'EXECUTE')
      OR has_function_privilege('careerops_runtime',wrapper_oid,'EXECUTE')
   THEN RAISE EXCEPTION 'Unexpected review wrapper or ACL'; END IF;
 END LOOP;
 IF NOT EXISTS(SELECT 1 FROM pg_authid WHERE rolname='careerops_review_reader'
     AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
     AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls AND rolpassword IS NULL)
 OR EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.member,m.roleid)
     WHERE r.rolname='careerops_review_reader')
 OR NOT has_database_privilege('careerops_review_reader','careerops','CONNECT')
 OR has_database_privilege('careerops_review_reader','careerops','CREATE,TEMP')
 OR NOT has_schema_privilege('careerops_review_reader','careerops','USAGE')
 OR has_schema_privilege('careerops_review_reader','careerops','CREATE')
 OR has_schema_privilege('careerops_review_reader','public','CREATE')
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='careerops'
       AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN
         has_table_privilege('careerops_review_reader',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
         ELSE false END)
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='careerops'
       AND CASE WHEN c.relkind='S' THEN
         has_sequence_privilege('careerops_review_reader',c.oid,'USAGE,SELECT,UPDATE')
         ELSE false END)
 OR EXISTS(SELECT 1 FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
     WHERE n.nspname='careerops' AND f.oid NOT IN
       (to_regprocedure('careerops.operator_review_status()'),to_regprocedure('careerops.operator_review_profile()'),to_regprocedure('careerops.operator_review_document()'))
       AND has_function_privilege('careerops_review_reader',f.oid,'EXECUTE'))
 THEN RAISE EXCEPTION 'Unsafe review reader permissions'; END IF;
END;
$restore_review_acl$;
SQL
  versions=$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'SELECT array_agg(version ORDER BY version)::text FROM careerops.schema_migrations')
  [[ "$versions" = "{1}" || "$versions" = "{1,2}" || "$versions" = "{1,2,3}" || "$versions" = "{1,2,3,4}" ]]
  test "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_status_reader' AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls AND rolpassword IS NULL")" = 1
  [[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_n8n_status_reader' AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls AND rolpassword IS NULL")" = 1 ]]
  [[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_review_reader' AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls AND rolpassword IS NULL")" = 1 ]]
  echo "PASS: business database restored"
fi
echo "Restored into isolated project. n8n NOT started. Inspect/deactivate restored workflows before any restart."


