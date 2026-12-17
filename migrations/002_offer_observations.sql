-- J03 additive migration; preserve all J02 data and permissions.
BEGIN;
DO $guard$ BEGIN
 IF current_database() <> 'careerops' THEN RAISE EXCEPTION 'Dedicated careerops database required'; END IF;
 IF (SELECT array_agg(version ORDER BY version) FROM careerops.schema_migrations) IS DISTINCT FROM ARRAY[1] THEN
  RAISE EXCEPTION 'Expected migration 001 only'; END IF;
END $guard$;
CREATE TABLE careerops.offer_observations(
 tenant_id uuid NOT NULL,
 source text NOT NULL,
 external_id text NOT NULL,
 profile_version integer NOT NULL,
 job_url text NOT NULL CHECK(length(job_url) BETWEEN 9 AND 2000 AND job_url LIKE 'https://%'),
 description text NOT NULL CHECK(length(description)<=100000),
 location text NOT NULL CHECK(length(location)<=1000),
 contract_signal text NOT NULL CHECK(length(contract_signal)<=250),
 score integer NOT NULL CHECK(score BETWEEN 0 AND 100),
 decision text NOT NULL CHECK(decision IN ('priority','review')),
 reasons jsonb NOT NULL CHECK(jsonb_typeof(reasons)='array' AND octet_length(reasons::text)<=8192),
 matched_skills jsonb NOT NULL CHECK(jsonb_typeof(matched_skills)='array' AND octet_length(matched_skills::text)<=8192),
 observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,source,external_id),
 FOREIGN KEY(tenant_id,source,external_id) REFERENCES careerops.offer_sources(tenant_id,source,external_id),
 FOREIGN KEY(tenant_id,profile_version) REFERENCES careerops.profiles(tenant_id,version)
);
CREATE FUNCTION careerops.observe_offer(t uuid,k text,e text,j text,r text,s text,x text,v integer,
 u text,d text,l text,c text,sc integer,decision_value text,why jsonb,skills jsonb)
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE o bigint; latest integer;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'READ COMMITTED required'; END IF;
 PERFORM 1 FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 SELECT max(version) INTO latest FROM careerops.profiles WHERE tenant_id=t AND approved;
 IF latest IS NULL OR v IS DISTINCT FROM latest THEN RAISE EXCEPTION 'latest approved profile required'; END IF;
 -- Trusted parser validates exact provider host; stored URLs are untrusted data, never fetched here.
 IF u IS NULL OR u !~ '^https://[^[:space:][:cntrl:]]+$' OR strpos(u,chr(92))>0 THEN RAISE EXCEPTION 'invalid job URL'; END IF;
 IF jsonb_typeof(why) IS DISTINCT FROM 'array' OR jsonb_typeof(skills) IS DISTINCT FROM 'array' THEN RAISE EXCEPTION 'invalid qualification arrays'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(why || skills) item(value) WHERE jsonb_typeof(value)<>'string') THEN RAISE EXCEPTION 'invalid qualification value'; END IF;
 -- Without a verified requisition reference, do not silently merge a different source identity.
 IF r='' AND EXISTS(
  SELECT 1 FROM careerops.offers o2 JOIN careerops.offer_sources os
    ON os.tenant_id=o2.tenant_id AND os.offer_id=o2.id
  WHERE o2.tenant_id=t AND o2.canonical_key=k
    AND (os.source,os.external_id) IS DISTINCT FROM (s,x)
 ) THEN RAISE EXCEPTION 'ambiguous reference-less identity'; END IF;
 o:=careerops.ingest_offer(t,k,e,j,r,s,x);
 INSERT INTO careerops.offer_observations(tenant_id,source,external_id,profile_version,job_url,description,location,contract_signal,score,decision,reasons,matched_skills)
 VALUES(t,s,x,v,u,d,l,c,sc,decision_value,why,skills)
 ON CONFLICT(tenant_id,source,external_id) DO UPDATE SET
 profile_version=excluded.profile_version,job_url=excluded.job_url,description=excluded.description,
 location=excluded.location,contract_signal=excluded.contract_signal,score=excluded.score,decision=excluded.decision,
 reasons=excluded.reasons,matched_skills=excluded.matched_skills,observed_at=clock_timestamp();
 INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'offer_observed',o::text);
 RETURN o;
END $$;
REVOKE ALL ON careerops.offer_observations FROM PUBLIC,careerops_runtime;
REVOKE ALL ON FUNCTION careerops.observe_offer(uuid,text,text,text,text,text,text,integer,text,text,text,text,integer,text,jsonb,jsonb) FROM PUBLIC,careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.observe_offer(uuid,text,text,text,text,text,text,integer,text,text,text,text,integer,text,jsonb,jsonb) TO careerops_runtime;
INSERT INTO careerops.schema_migrations(version) VALUES(2);
COMMIT;
