-- J04 private documentary profile. Separate from qualification profile.
BEGIN;
DO $guard$ BEGIN
 IF current_database() <> 'careerops' THEN RAISE EXCEPTION 'Dedicated careerops database required'; END IF;
 IF (SELECT array_agg(version ORDER BY version) FROM careerops.schema_migrations) IS DISTINCT FROM ARRAY[1,2] THEN
  RAISE EXCEPTION 'Expected migrations 001 and 002'; END IF;
END $guard$;
CREATE TABLE careerops.cv_documents(
 tenant_id uuid NOT NULL REFERENCES careerops.tenants(id),
 version integer NOT NULL CHECK(version>0),
 data jsonb NOT NULL CHECK(jsonb_typeof(data)='object' AND octet_length(data::text)<=1000000),
 approved boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,version)
);
CREATE FUNCTION careerops.put_cv_document(t uuid,p jsonb) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE v integer;
BEGIN
 PERFORM 1 FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 IF jsonb_typeof(p) IS DISTINCT FROM 'object' OR p->'approved' IS DISTINCT FROM 'false'::jsonb
 OR jsonb_typeof(p->'facts') IS DISTINCT FROM 'array'
 OR jsonb_typeof(p->'contact') IS DISTINCT FROM 'array'
 OR p->>'locale' IS DISTINCT FROM 'fr' THEN RAISE EXCEPTION 'invalid documentary draft'; END IF;
 IF (SELECT count(*) FROM jsonb_object_keys(p))<>7 OR NOT p ?& ARRAY['version','name','headline','contact','facts','approved','locale'] THEN
  RAISE EXCEPTION 'invalid documentary keys'; END IF;
 IF jsonb_typeof(p->'name') IS DISTINCT FROM 'string' OR jsonb_typeof(p->'headline') IS DISTINCT FROM 'string'
 OR length(btrim(p->>'name')) NOT BETWEEN 1 AND 100 OR length(btrim(p->>'headline')) NOT BETWEEN 1 AND 150
 OR jsonb_array_length(p->'facts') NOT BETWEEN 1 AND 500 OR jsonb_array_length(p->'contact')>5 THEN
  RAISE EXCEPTION 'invalid documentary fields'; END IF;
 -- Detailed field, fact and glyph validation is performed by the trusted Python importer.
 SELECT coalesce(max(version),0)+1 INTO v FROM careerops.cv_documents WHERE tenant_id=t;
 IF p->'version' IS DISTINCT FROM to_jsonb(v) THEN RAISE EXCEPTION 'document version mismatch'; END IF;
 INSERT INTO careerops.cv_documents(tenant_id,version,data) VALUES(t,v,p);
 INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'cv_document_draft',v::text);
 RETURN v;
END $$;
CREATE FUNCTION careerops.approve_cv_document(t uuid,v integer) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
BEGIN
 PERFORM 1 FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown tenant'; END IF;
 UPDATE careerops.cv_documents SET approved=true WHERE tenant_id=t AND version=v AND NOT approved;
 IF NOT FOUND THEN RAISE EXCEPTION 'unknown or already approved document'; END IF;
 INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'cv_document_approved',v::text);
END $$;
CREATE FUNCTION careerops.approved_cv_document(t uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
 SELECT jsonb_set(data,'{approved}','true'::jsonb)
 FROM careerops.cv_documents WHERE tenant_id=t AND approved ORDER BY version DESC LIMIT 1
$$;
REVOKE ALL ON careerops.cv_documents FROM PUBLIC,careerops_runtime;
REVOKE ALL ON FUNCTION careerops.put_cv_document(uuid,jsonb),careerops.approve_cv_document(uuid,integer),careerops.approved_cv_document(uuid) FROM PUBLIC,careerops_runtime;
-- Only the trusted operator may import/approve. Runtime may read approved version via API.
GRANT EXECUTE ON FUNCTION careerops.approved_cv_document(uuid) TO careerops_runtime;
INSERT INTO careerops.schema_migrations(version) VALUES(3);
COMMIT;
