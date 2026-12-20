-- Additive, tenant-bound private composition reader. NOLOGIN, no credential.
-- psql -v review_tenant=<UUID> privately, only against stopped schema 004.
-- This identity reads approved documentary data: never grant it to n8n or
-- the dashboard. No business DML, no activation, no transport configuration.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
SET LOCAL careerops.review_tenant TO :'review_tenant';
DO $guard$
DECLARE t uuid := current_setting('careerops.review_tenant')::uuid;
BEGIN
 IF current_database()<>'careerops' OR
    (SELECT array_agg(version ORDER BY version) FROM careerops.schema_migrations)
      IS DISTINCT FROM ARRAY[1,2,3,4] OR
    NOT EXISTS(SELECT 1 FROM careerops.tenants WHERE id=t AND
       mode='simulation' AND emergency_stop AND NOT live_consent) THEN
   RAISE EXCEPTION 'Expected stopped simulation tenant and schema 004';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_proc p
      WHERE p.oid=to_regprocedure('careerops.operator_simulation_status()')
      AND p.proowner='careerops_owner'::regrole AND p.prosecdef AND p.provolatile='s'
      AND p.prorettype='jsonb'::regtype AND p.pronargs=0
      AND cardinality(p.proconfig)=1 AND replace(p.proconfig[1],' ','')='search_path=pg_catalog,careerops'
      AND p.prosrc=format('SELECT careerops.simulation_status(%L::uuid)',t::text))
 THEN RAISE EXCEPTION 'Review tenant must match existing qualified status wrapper'; END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='careerops_review_reader')
 OR EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
           WHERE n.nspname='careerops' AND p.proname IN
              ('operator_review_status','operator_review_profile','operator_review_document'))
 THEN RAISE EXCEPTION 'Existing or partial review identity; reconcile, do not overwrite'; END IF;
END;
$guard$;
CREATE ROLE careerops_review_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB
 NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
GRANT CONNECT ON DATABASE careerops TO careerops_review_reader;
SET ROLE careerops_owner;
DO $wrapper$
DECLARE t uuid := current_setting('careerops.review_tenant')::uuid;
        names text[] := ARRAY['operator_review_status','operator_review_profile','operator_review_document'];
        funcs text[] := ARRAY['simulation_status','approved_profile','approved_cv_document'];
BEGIN
 FOR i IN 1..3 LOOP
   EXECUTE format('CREATE FUNCTION careerops.%I() RETURNS jsonb
     LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,careerops AS %L',
     names[i],format('SELECT careerops.%I(%L::uuid)',funcs[i],t::text));
   EXECUTE format('REVOKE ALL ON FUNCTION careerops.%I() FROM PUBLIC,careerops_runtime,careerops_status_reader,careerops_n8n_status_reader',names[i]);
   EXECUTE format('GRANT EXECUTE ON FUNCTION careerops.%I() TO careerops_review_reader',names[i]);
 END LOOP;
END;
$wrapper$;
GRANT USAGE ON SCHEMA careerops TO careerops_review_reader;
RESET ROLE;
-- CASE guards relation-kind-specific privilege functions: SQL AND evaluation
-- order is not guaranteed, so an index must never reach a sequence check.
DO $check$
DECLARE t uuid := current_setting('careerops.review_tenant')::uuid;
        names text[] := ARRAY['operator_review_status','operator_review_profile','operator_review_document'];
        funcs text[] := ARRAY['simulation_status','approved_profile','approved_cv_document'];
        wrapper_oid oid;
BEGIN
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
$check$;
COMMIT;
SELECT 'PASS: private composition reader provisioned disabled';
