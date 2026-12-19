-- Optional private dashboard projection, separate from the deployed status API.
-- Trusted administrator, explicit tenant UUID, schema 004, stopped simulation.
-- No credential, LOGIN, migration, direct table grant, business DML or workflow.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
SET LOCAL careerops.activity_tenant TO :'status_tenant';
DO $guard$
DECLARE t uuid := current_setting('careerops.activity_tenant')::uuid;
BEGIN
 IF current_database()<>'careerops' OR
    (SELECT array_agg(version ORDER BY version) FROM careerops.schema_migrations)
       IS DISTINCT FROM ARRAY[1,2,3,4] OR
    NOT EXISTS(SELECT 1 FROM careerops.tenants WHERE id=t AND mode='simulation' AND emergency_stop AND NOT live_consent)
 THEN RAISE EXCEPTION 'Expected stopped schema 004 tenant'; END IF;
 IF to_regprocedure('careerops.operator_dashboard_activity()') IS NOT NULL THEN
   RAISE EXCEPTION 'Activity function exists; reconcile before changes';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='careerops_status_reader' AND NOT rolsuper
    AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls)
 OR EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.member,m.roleid) WHERE r.rolname='careerops_status_reader')
 OR NOT EXISTS(SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure('careerops.operator_simulation_status()')
    AND p.proowner='careerops_owner'::regrole AND p.prosecdef AND p.provolatile='s' AND p.prorettype='jsonb'::regtype
    AND cardinality(p.proconfig)=1 AND replace(p.proconfig[1],' ','')='search_path=pg_catalog,careerops'
    AND p.prosrc=format('SELECT careerops.simulation_status(%L::uuid)',t::text))
 OR has_schema_privilege('careerops_status_reader','careerops','CREATE')
 OR has_database_privilege('careerops_status_reader','careerops','CREATE')
 OR NOT has_function_privilege('careerops_status_reader','careerops.operator_simulation_status()','EXECUTE')
 OR has_function_privilege('careerops_runtime','careerops.operator_simulation_status()','EXECUTE')
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='careerops' AND c.relkind IN ('r','p','v','m','f')
      AND has_table_privilege('careerops_status_reader',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
 OR EXISTS(SELECT 1 FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
    WHERE n.nspname='careerops' AND f.oid<>to_regprocedure('careerops.operator_simulation_status()')
      AND has_function_privilege('careerops_status_reader',f.oid,'EXECUTE'))
 THEN RAISE EXCEPTION 'Unqualified or differently scoped status reader'; END IF;
END;
$guard$;
SET ROLE careerops_owner;
DO $install$
DECLARE t uuid := current_setting('careerops.activity_tenant')::uuid;
        projection text;
BEGIN
 projection := format($projection$
 WITH scope AS (SELECT %L::uuid AS tenant_id)
 SELECT jsonb_build_object(
 'offer_count',(SELECT count(*) FROM careerops.offers WHERE tenant_id=(SELECT tenant_id FROM scope)),
 'offers',(SELECT coalesce(jsonb_agg(to_jsonb(q)-'sort_at' ORDER BY q.sort_at DESC,q.id DESC),'[]'::jsonb) FROM (
   SELECT id,employer,title,created_at AS sort_at,to_char(created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"') AS created_at
   FROM careerops.offers WHERE tenant_id=(SELECT tenant_id FROM scope) ORDER BY sort_at DESC,id DESC LIMIT 25) q),
 'application_count',(SELECT count(*) FROM careerops.applications WHERE tenant_id=(SELECT tenant_id FROM scope)),
 'applications',(SELECT coalesce(jsonb_agg(to_jsonb(q)-'sort_at' ORDER BY q.sort_at DESC,q.id DESC),'[]'::jsonb) FROM (
   SELECT a.id,o.employer,o.title,a.channel,a.created_at AS sort_at,
     CASE WHEN EXISTS(SELECT 1 FROM careerops.simulation_ledger l WHERE l.tenant_id=a.tenant_id AND l.application_id=a.id)
       THEN 'simulated_not_sent'
       WHEN EXISTS(SELECT 1 FROM careerops.reservations r WHERE r.tenant_id=a.tenant_id AND r.application_id=a.id)
       THEN 'reserved' ELSE 'prepared' END AS status,
     to_char(a.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"') AS created_at
   FROM careerops.applications a JOIN careerops.offers o ON o.tenant_id=a.tenant_id AND o.id=a.offer_id
   WHERE a.tenant_id=(SELECT tenant_id FROM scope) ORDER BY a.created_at DESC,a.id DESC LIMIT 25) q),
 'profile_version_count',(SELECT count(*) FROM careerops.cv_documents WHERE tenant_id=(SELECT tenant_id FROM scope)),
 'profile_versions',(SELECT coalesce(jsonb_agg(to_jsonb(q) ORDER BY q.version DESC),'[]'::jsonb) FROM (
   SELECT version,approved,to_char(created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"') AS created_at
   FROM careerops.cv_documents WHERE tenant_id=(SELECT tenant_id FROM scope) ORDER BY version DESC LIMIT 25) q),
 'artifact_count',(SELECT count(*) FROM careerops.cv_artifacts WHERE tenant_id=(SELECT tenant_id FROM scope)),
 'artifacts',(SELECT coalesce(jsonb_agg(to_jsonb(q)-'sort_at' ORDER BY q.sort_at DESC,q.application_id DESC,q.documentary_version DESC),'[]'::jsonb) FROM (
   SELECT c.application_id,c.documentary_version,o.employer,o.title,c.created_at AS sort_at,
     to_char(c.created_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"') AS created_at
   FROM careerops.cv_artifacts c JOIN careerops.applications a ON a.tenant_id=c.tenant_id AND a.id=c.application_id
   JOIN careerops.offers o ON o.tenant_id=a.tenant_id AND o.id=a.offer_id
   WHERE c.tenant_id=(SELECT tenant_id FROM scope) ORDER BY c.created_at DESC,c.application_id DESC,c.documentary_version DESC LIMIT 25) q),
 'simulation_count',(SELECT count(*) FROM careerops.simulation_ledger WHERE tenant_id=(SELECT tenant_id FROM scope)),
 'simulations',(SELECT coalesce(jsonb_agg(to_jsonb(q)-'sort_at' ORDER BY q.sort_at DESC,q.application_id DESC),'[]'::jsonb) FROM (
   SELECT l.application_id,o.employer,o.title,'simulated_not_sent'::text AS status,l.recorded_at AS sort_at,
     to_char(l.recorded_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"') AS recorded_at
   FROM careerops.simulation_ledger l JOIN careerops.applications a ON a.tenant_id=l.tenant_id AND a.id=l.application_id
   JOIN careerops.offers o ON o.tenant_id=a.tenant_id AND o.id=a.offer_id
   WHERE l.tenant_id=(SELECT tenant_id FROM scope) ORDER BY l.recorded_at DESC,l.application_id DESC LIMIT 25) q))
 FROM careerops.tenants WHERE id=(SELECT tenant_id FROM scope) AND mode='simulation' AND NOT live_consent
 $projection$,t::text);
 EXECUTE format('CREATE FUNCTION careerops.operator_dashboard_activity() RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,careerops AS %L',projection);
END;
$install$;
REVOKE ALL ON FUNCTION careerops.operator_dashboard_activity() FROM PUBLIC,careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.operator_dashboard_activity() TO careerops_status_reader;
RESET ROLE;
DO $check$
BEGIN
 IF NOT has_function_privilege('careerops_status_reader','careerops.operator_dashboard_activity()','EXECUTE')
 OR has_function_privilege('careerops_status_reader','careerops.operator_dashboard_activity()','EXECUTE WITH GRANT OPTION')
 OR has_function_privilege('careerops_runtime','careerops.operator_dashboard_activity()','EXECUTE')
 OR EXISTS(SELECT 1 FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
    WHERE n.nspname='careerops' AND f.oid NOT IN (to_regprocedure('careerops.operator_simulation_status()'),to_regprocedure('careerops.operator_dashboard_activity()'))
      AND has_function_privilege('careerops_status_reader',f.oid,'EXECUTE'))
 THEN RAISE EXCEPTION 'Unexpected activity privileges'; END IF;
END;
$check$;
COMMIT;
SELECT 'PASS: tenant-bound dashboard activity provisioned; role configuration unchanged';
