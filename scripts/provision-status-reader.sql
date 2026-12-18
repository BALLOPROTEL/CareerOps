-- Additive, tenant-bound status reader, disabled on creation.
-- Run only as trusted DB administrator against schema 004. Set
-- psql -v status_tenant=<UUID> privately. No password, no login, no DML.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
SET LOCAL careerops.status_tenant TO :'status_tenant';
DO $guard$
DECLARE t uuid := current_setting('careerops.status_tenant')::uuid;
BEGIN
 IF current_database()<>'careerops' OR
    (SELECT array_agg(version ORDER BY version) FROM careerops.schema_migrations)
      IS DISTINCT FROM ARRAY[1,2,3,4] THEN
   RAISE EXCEPTION 'Expected dedicated schema 004';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM careerops.tenants WHERE id=t AND
       mode='simulation' AND emergency_stop AND NOT live_consent) THEN
   RAISE EXCEPTION 'Expected stopped simulation tenant';
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='careerops_status_reader') OR
    to_regprocedure('careerops.operator_simulation_status()') IS NOT NULL THEN
   RAISE EXCEPTION 'Existing or partial status identity; reconcile, do not overwrite';
 END IF;
END;
$guard$;
CREATE ROLE careerops_status_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB
 NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
GRANT CONNECT ON DATABASE careerops TO careerops_status_reader;
SET ROLE careerops_owner;
DO $wrapper$
DECLARE t uuid := current_setting('careerops.status_tenant')::uuid;
BEGIN
 EXECUTE format(
  'CREATE FUNCTION careerops.operator_simulation_status() RETURNS jsonb
   LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,careerops
   AS %L', format('SELECT careerops.simulation_status(%L::uuid)',t::text));
END;
$wrapper$;
REVOKE ALL ON FUNCTION careerops.operator_simulation_status() FROM PUBLIC,careerops_runtime;
GRANT USAGE ON SCHEMA careerops TO careerops_status_reader;
GRANT EXECUTE ON FUNCTION careerops.operator_simulation_status() TO careerops_status_reader;
RESET ROLE;
DO $check$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_authid WHERE rolname='careerops_status_reader'
     AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
     AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls AND rolpassword IS NULL)
 OR EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member
     WHERE r.rolname='careerops_status_reader')
 OR NOT has_function_privilege('careerops_status_reader','careerops.operator_simulation_status()','EXECUTE')
 OR has_function_privilege('careerops_status_reader','careerops.simulation_status(uuid)','EXECUTE')
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='careerops' AND c.relkind IN ('r','p','v','m','f')
       AND has_table_privilege('careerops_status_reader',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
 OR EXISTS(SELECT 1 FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
     WHERE n.nspname='careerops' AND f.oid<>to_regprocedure('careerops.operator_simulation_status()')
       AND has_function_privilege('careerops_status_reader',f.oid,'EXECUTE'))
 THEN RAISE EXCEPTION 'Unexpected status reader permissions'; END IF;
END;
$check$;
COMMIT;
SELECT 'PASS: tenant-bound status reader provisioned disabled';
