-- Additive, dedicated bridge reader. Explicitly disabled on creation.
-- The already qualified status function must target the exact stopped tenant.
-- No password, LOGIN, migration, business DML or dashboard activity grant.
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
      IS DISTINCT FROM ARRAY[1,2,3,4] OR
    NOT EXISTS(SELECT 1 FROM careerops.tenants WHERE id=t AND
       mode='simulation' AND emergency_stop AND NOT live_consent) THEN
   RAISE EXCEPTION 'Expected stopped simulation tenant and schema 004';
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='careerops_n8n_status_reader') THEN
   RAISE EXCEPTION 'Existing or partial bridge identity; reconcile, do not overwrite';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_proc p
      WHERE p.oid=to_regprocedure('careerops.operator_simulation_status()')
      AND p.proowner='careerops_owner'::regrole AND p.prosecdef AND p.provolatile='s'
      AND p.prorettype='jsonb'::regtype AND p.pronargs=0
      AND cardinality(p.proconfig)=1 AND replace(p.proconfig[1],' ','')='search_path=pg_catalog,careerops'
      AND p.prosrc=format('SELECT careerops.simulation_status(%L::uuid)',t::text))
    OR NOT has_function_privilege('careerops_status_reader','careerops.operator_simulation_status()','EXECUTE')
    OR has_function_privilege('careerops_runtime','careerops.operator_simulation_status()','EXECUTE')
 THEN RAISE EXCEPTION 'Expected exact qualified status wrapper for tenant'; END IF;
END;
$guard$;
CREATE ROLE careerops_n8n_status_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB
 NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
GRANT CONNECT ON DATABASE careerops TO careerops_n8n_status_reader;
SET ROLE careerops_owner;
GRANT USAGE ON SCHEMA careerops TO careerops_n8n_status_reader;
GRANT EXECUTE ON FUNCTION careerops.operator_simulation_status() TO careerops_n8n_status_reader;
RESET ROLE;
DO $check$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_authid WHERE rolname='careerops_n8n_status_reader'
     AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
     AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls AND rolpassword IS NULL)
 OR EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.member,m.roleid)
     WHERE r.rolname='careerops_n8n_status_reader')
 OR NOT has_function_privilege('careerops_n8n_status_reader','careerops.operator_simulation_status()','EXECUTE')
 OR has_function_privilege('careerops_n8n_status_reader','careerops.operator_simulation_status()','EXECUTE WITH GRANT OPTION')
 OR NOT has_database_privilege('careerops_n8n_status_reader','careerops','CONNECT')
 OR has_database_privilege('careerops_n8n_status_reader','careerops','CREATE')
 OR NOT has_schema_privilege('careerops_n8n_status_reader','careerops','USAGE')
 OR has_schema_privilege('careerops_n8n_status_reader','careerops','CREATE')
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='careerops' AND c.relkind IN ('r','p','v','m','f')
       AND has_table_privilege('careerops_n8n_status_reader',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
 OR EXISTS(SELECT 1 FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
     WHERE n.nspname='careerops' AND f.oid<>to_regprocedure('careerops.operator_simulation_status()')
       AND has_function_privilege('careerops_n8n_status_reader',f.oid,'EXECUTE'))
 THEN RAISE EXCEPTION 'Unexpected bridge reader permissions'; END IF;
END;
$check$;
COMMIT;
SELECT 'PASS: dedicated n8n status reader provisioned disabled';
