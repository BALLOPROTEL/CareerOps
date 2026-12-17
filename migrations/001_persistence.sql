-- J02 migration 001. Apply in a dedicated careerops database, never n8n.
BEGIN;
DO $guard$ BEGIN
 IF current_database() <> 'careerops' THEN RAISE EXCEPTION 'Dedicated careerops database required'; END IF;
END $guard$;
CREATE SCHEMA careerops;
REVOKE ALL ON SCHEMA careerops FROM PUBLIC;
CREATE TABLE careerops.schema_migrations(version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE careerops.tenants(
 id uuid PRIMARY KEY,
 mode text NOT NULL DEFAULT 'simulation' CHECK(mode='simulation'),
 emergency_stop boolean NOT NULL DEFAULT true,
 daily_limit integer NOT NULL DEFAULT 10 CHECK(daily_limit BETWEEN 1 AND 10),
 live_consent boolean NOT NULL DEFAULT false CHECK(NOT live_consent)
);
CREATE TABLE careerops.profiles(
 tenant_id uuid NOT NULL REFERENCES careerops.tenants(id),
 version integer NOT NULL CHECK(version>0),
 data jsonb NOT NULL CHECK(jsonb_typeof(data)='object'),
 approved boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,version)
);
CREATE TABLE careerops.offers(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 tenant_id uuid NOT NULL REFERENCES careerops.tenants(id),
 canonical_key text NOT NULL CHECK(canonical_key ~ '^[0-9a-f]{64}$'),
 employer text NOT NULL CHECK(length(employer) BETWEEN 1 AND 250),
 title text NOT NULL CHECK(length(title) BETWEEN 1 AND 250),
 reference text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(tenant_id,canonical_key), UNIQUE(tenant_id,id)
);
CREATE TABLE careerops.offer_sources(
 tenant_id uuid NOT NULL,
 source text NOT NULL CHECK(length(source) BETWEEN 1 AND 100),
 external_id text NOT NULL CHECK(length(external_id) BETWEEN 1 AND 500),
 offer_id bigint NOT NULL,
 PRIMARY KEY(tenant_id,source,external_id),
 FOREIGN KEY(tenant_id,offer_id) REFERENCES careerops.offers(tenant_id,id)
);
CREATE TABLE careerops.applications(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 tenant_id uuid NOT NULL,
 offer_id bigint NOT NULL,
 profile_version integer NOT NULL,
 channel text NOT NULL CHECK(channel IN ('email','portal','spontaneous')),
 state text NOT NULL DEFAULT 'prepared' CHECK(state='prepared'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(tenant_id,offer_id), UNIQUE(tenant_id,id),
 FOREIGN KEY(tenant_id,offer_id) REFERENCES careerops.offers(tenant_id,id),
 FOREIGN KEY(tenant_id,profile_version) REFERENCES careerops.profiles(tenant_id,version)
);
CREATE TABLE careerops.reservations(
 tenant_id uuid NOT NULL,
 request_id uuid NOT NULL,
 application_id bigint NOT NULL,
 quota_day date NOT NULL,
 mode text NOT NULL DEFAULT 'simulation' CHECK(mode='simulation'),
 outcome text NOT NULL DEFAULT 'simulated' CHECK(outcome='simulated'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,request_id),
 UNIQUE(tenant_id,application_id,mode),
 FOREIGN KEY(tenant_id,application_id) REFERENCES careerops.applications(tenant_id,id)
);
CREATE INDEX reservation_quota ON careerops.reservations(tenant_id,quota_day,mode);
CREATE TABLE careerops.audit(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 tenant_id uuid NOT NULL REFERENCES careerops.tenants(id),
 event text NOT NULL,
 object_id text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
-- Only trusted operator provisions tenants, approves profiles and changes controls.
-- No direct table writes for the service role. All mutations lock the tenant row.
CREATE FUNCTION careerops.put_profile(t uuid,p jsonb) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE v integer;
BEGIN
 PERFORM 1 FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 IF jsonb_typeof(p) IS DISTINCT FROM 'object'
 OR jsonb_typeof(p->'target_roles') IS DISTINCT FROM 'array'
 OR jsonb_typeof(p->'skills') IS DISTINCT FROM 'array'
 OR jsonb_typeof(p->'availability') IS DISTINCT FROM 'string'
 OR p->>'availability' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
 THEN RAISE EXCEPTION 'invalid profile'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_object_keys(p) AS k(key) WHERE key NOT IN ('target_roles','skills','availability','regions','contract_types')) THEN RAISE EXCEPTION 'unknown profile fields'; END IF;
 IF jsonb_array_length(p->'target_roles')=0 OR jsonb_array_length(p->'skills')=0 THEN RAISE EXCEPTION 'empty profile lists'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements((p->'target_roles') || (p->'skills')) AS item(value) WHERE jsonb_typeof(value)<>'string' OR btrim(value #>> '{}')='') THEN RAISE EXCEPTION 'invalid profile list'; END IF;
 IF p ? 'regions' THEN
  IF jsonb_typeof(p->'regions')<>'array' THEN RAISE EXCEPTION 'invalid regions'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(p->'regions') AS item(value) WHERE jsonb_typeof(value)<>'string' OR btrim(value #>> '{}')='') THEN RAISE EXCEPTION 'invalid regions'; END IF;
 END IF;
 IF p ? 'contract_types' THEN
  IF jsonb_typeof(p->'contract_types')<>'array' THEN RAISE EXCEPTION 'invalid contract types'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(p->'contract_types') AS item(value) WHERE jsonb_typeof(value)<>'string' OR btrim(value #>> '{}')='') THEN RAISE EXCEPTION 'invalid contract types'; END IF;
 END IF;
 PERFORM (p->>'availability')::date;
 SELECT coalesce(max(version),0)+1 INTO v FROM careerops.profiles WHERE tenant_id=t;
 INSERT INTO careerops.profiles(tenant_id,version,data) VALUES(t,v,p);
 INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'profile_draft',v::text);
 RETURN v;
END $$;
CREATE FUNCTION careerops.approve_profile(t uuid,v integer) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
BEGIN
 PERFORM 1 FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 UPDATE careerops.profiles SET approved=true WHERE tenant_id=t AND version=v AND NOT approved;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown or already approved profile'; END IF;
 INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'profile_approved',v::text);
END $$;
CREATE FUNCTION careerops.set_controls(t uuid,stop boolean,lim integer) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
BEGIN
 UPDATE careerops.tenants SET emergency_stop=stop,daily_limit=lim WHERE id=t;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'controls_changed',jsonb_build_object('stop',stop,'daily_limit',lim)::text);
END $$;
CREATE FUNCTION careerops.ingest_offer(t uuid,k text,e text,j text,r text,s text,x text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE o bigint; existing bigint; expected text; kind text; identity_value text;
BEGIN
 PERFORM 1 FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 IF e IS NULL OR j IS NULL OR r IS NULL OR k IS NULL OR btrim(e)='' OR btrim(j)='' THEN RAISE EXCEPTION 'invalid offer identity'; END IF;
 kind := CASE WHEN r='' THEN 'title' ELSE 'ref' END;
 identity_value := CASE WHEN r='' THEN j ELSE r END;
 expected := encode(sha256(convert_to(length(t::text)||':'||t::text||length(e)||':'||e||length(kind)||':'||kind||length(identity_value)||':'||identity_value,'UTF8')),'hex');
 IF k<>expected THEN RAISE EXCEPTION 'canonical key mismatch'; END IF;
 SELECT id INTO o FROM careerops.offers WHERE tenant_id=t AND canonical_key=k;
 SELECT offer_id INTO existing FROM careerops.offer_sources WHERE tenant_id=t AND source=s AND external_id=x;
 IF existing IS NOT NULL AND existing IS DISTINCT FROM o THEN RAISE EXCEPTION 'source identity conflict; manual reconciliation'; END IF;
 IF o IS NULL THEN
  -- Conservative block when a reference-less and referenced listing share normalized title/employer.
  IF EXISTS(SELECT 1 FROM careerops.offers WHERE tenant_id=t AND employer=e AND title=j
            AND (reference='' OR r='')) THEN RAISE EXCEPTION 'ambiguous offer; manual reconciliation'; END IF;
  INSERT INTO careerops.offers(tenant_id,canonical_key,employer,title,reference) VALUES(t,k,e,j,r) RETURNING id INTO o;
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'offer_ingested',o::text);
 END IF;
 INSERT INTO careerops.offer_sources(tenant_id,source,external_id,offer_id) VALUES(t,s,x,o)
 ON CONFLICT(tenant_id,source,external_id) DO NOTHING;
 RETURN o;
END $$;
CREATE FUNCTION careerops.prepare_application(t uuid,o bigint,v integer,ch text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE a bigint; prev_v integer; prev_ch text;
BEGIN
 PERFORM 1 FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 IF NOT EXISTS(SELECT 1 FROM careerops.profiles WHERE tenant_id=t AND version=v AND approved) THEN
  RAISE EXCEPTION 'approved profile required'; END IF;
 SELECT id,profile_version,channel INTO a,prev_v,prev_ch FROM careerops.applications WHERE tenant_id=t AND offer_id=o;
 IF a IS NOT NULL THEN
  IF prev_v<>v OR prev_ch<>ch THEN RAISE EXCEPTION 'application identity conflict'; END IF;
  RETURN a;
 END IF;
 INSERT INTO careerops.applications(tenant_id,offer_id,profile_version,channel) VALUES(t,o,v,ch) RETURNING id INTO a;
 INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'application_prepared',a::text);
 RETURN a;
END $$;
CREATE FUNCTION careerops.reserve_simulation(t uuid,a bigint,req uuid) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE p careerops.tenants%ROWTYPE; old_app bigint; d date; n integer;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN
  RAISE EXCEPTION 'READ COMMITTED required for quota reservation';
 END IF;
 IF req IS NULL THEN RAISE EXCEPTION 'request id required'; END IF;
 SELECT * INTO p FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 -- A retry returns a historical result, never permission to send.
 SELECT application_id INTO old_app FROM careerops.reservations WHERE tenant_id=t AND request_id=req;
 IF FOUND THEN
  IF old_app<>a THEN RAISE EXCEPTION 'idempotency key conflict'; END IF;
  RETURN 'already_simulated';
 END IF;
 IF p.emergency_stop THEN
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'simulation_blocked_stop',req::text);
  RETURN 'stopped';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM careerops.applications WHERE tenant_id=t AND id=a) THEN RAISE EXCEPTION 'unknown application'; END IF;
 IF EXISTS(SELECT 1 FROM careerops.reservations WHERE tenant_id=t AND application_id=a) THEN
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'simulation_blocked_duplicate',req::text);
  RETURN 'duplicate';
 END IF;
 d := (clock_timestamp() AT TIME ZONE 'Europe/Paris')::date;
 SELECT count(*) INTO n FROM careerops.reservations WHERE tenant_id=t AND quota_day=d AND mode='simulation';
 IF n>=p.daily_limit THEN
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'simulation_blocked_quota',req::text);
  RETURN 'quota_reached';
 END IF;
 INSERT INTO careerops.reservations(tenant_id,request_id,application_id,quota_day) VALUES(t,req,a,d);
 INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'simulation_reserved',a::text);
 RETURN 'simulated';
END $$;
-- Read only through the trusted service boundary, never expose this role to end users.
CREATE FUNCTION careerops.approved_profile(t uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
 SELECT jsonb_build_object('version',version,'data',data)
 FROM careerops.profiles WHERE tenant_id=t AND approved ORDER BY version DESC LIMIT 1
$$;
CREATE FUNCTION careerops.simulation_status(t uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
 SELECT jsonb_build_object('mode',p.mode,'emergency_stop',p.emergency_stop,'daily_limit',p.daily_limit,
  'quota_day',(statement_timestamp() AT TIME ZONE 'Europe/Paris')::date,
  'simulated_today',(SELECT count(*) FROM careerops.reservations r WHERE r.tenant_id=p.id
   AND r.quota_day=(statement_timestamp() AT TIME ZONE 'Europe/Paris')::date AND r.mode='simulation'),
  'applications_sent',0)
 FROM careerops.tenants p WHERE p.id=t
$$;
REVOKE ALL ON ALL TABLES IN SCHEMA careerops FROM PUBLIC,careerops_runtime;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA careerops FROM PUBLIC,careerops_runtime;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA careerops FROM PUBLIC,careerops_runtime;
GRANT USAGE ON SCHEMA careerops TO careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.put_profile(uuid,jsonb),
 careerops.ingest_offer(uuid,text,text,text,text,text,text),
 careerops.prepare_application(uuid,bigint,integer,text),
 careerops.reserve_simulation(uuid,bigint,uuid),
 careerops.approved_profile(uuid), careerops.simulation_status(uuid) TO careerops_runtime;
INSERT INTO careerops.schema_migrations(version) VALUES(1);
COMMIT;
