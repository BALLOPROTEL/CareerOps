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

-- Immutable review-only artifacts. The trusted renderer supplies PDF bytes.
CREATE TABLE careerops.cv_artifacts(
 tenant_id uuid NOT NULL,
 application_id bigint NOT NULL,
 documentary_version integer NOT NULL,
 qualification_version integer NOT NULL,
 fact_ids jsonb NOT NULL CHECK(jsonb_typeof(fact_ids)='array'),
 pdf bytea NOT NULL CHECK(octet_length(pdf) BETWEEN 8 AND 2097152),
 message text NOT NULL CHECK(octet_length(message) BETWEEN 1 AND 32768),
 cv_sha256 text NOT NULL CHECK(cv_sha256 ~ '^[0-9a-f]{64}
 message_sha256 text NOT NULL CHECK(message_sha256 ~ '^[0-9a-f]{64}
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,application_id,documentary_version),
 FOREIGN KEY(tenant_id,application_id) REFERENCES careerops.applications(tenant_id,id),
 FOREIGN KEY(tenant_id,documentary_version) REFERENCES careerops.cv_documents(tenant_id,version),
 FOREIGN KEY(tenant_id,qualification_version) REFERENCES careerops.profiles(tenant_id,version)
);
CREATE FUNCTION careerops.store_cv_artifacts(t uuid,a bigint,dv integer,qv integer,ids jsonb,content bytea,msg text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE p careerops.tenants%ROWTYPE; old_row careerops.cv_artifacts%ROWTYPE; doc jsonb; cvhash text; msghash text;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'READ COMMITTED required'; END IF;
 SELECT * INTO p FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND OR p.emergency_stop OR p.mode<>'simulation' OR p.live_consent THEN RAISE EXCEPTION 'simulation disabled'; END IF;
 IF NOT EXISTS(SELECT 1 FROM careerops.applications WHERE tenant_id=t AND id=a AND profile_version=qv) OR
 qv IS DISTINCT FROM (SELECT max(version) FROM careerops.profiles WHERE tenant_id=t AND approved) THEN
  RAISE EXCEPTION 'approved application profile required'; END IF;
 SELECT data INTO doc FROM careerops.cv_documents WHERE tenant_id=t AND approved AND version=dv
 AND version=(SELECT max(version) FROM careerops.cv_documents WHERE tenant_id=t AND approved);
 IF NOT FOUND THEN RAISE EXCEPTION 'latest approved document required'; END IF;
 IF jsonb_typeof(ids) IS DISTINCT FROM 'array' OR jsonb_array_length(ids) NOT BETWEEN 1 AND 30 THEN RAISE EXCEPTION 'invalid selected facts'; END IF;
 IF (SELECT count(DISTINCT value) FROM jsonb_array_elements(ids))<>jsonb_array_length(ids) OR EXISTS(
  SELECT 1 FROM jsonb_array_elements(ids) AS selected(value)
  WHERE jsonb_typeof(selected.value)<>'string' OR NOT EXISTS(
   SELECT 1 FROM jsonb_array_elements(doc->'facts') AS fact(value)
   WHERE fact.value->'id'=selected.value AND fact.value->'approved'='true'::jsonb
  )
 ) THEN RAISE EXCEPTION 'unapproved or duplicate selected fact'; END IF;
 IF content IS NULL OR octet_length(content) NOT BETWEEN 8 AND 2097152 OR substring(content FROM 1 FOR 5)<>convert_to('%PDF-','UTF8')
 OR msg IS NULL OR octet_length(msg) NOT BETWEEN 1 AND 32768 THEN RAISE EXCEPTION 'invalid artifact payload'; END IF;
 cvhash:=encode(sha256(content),'hex');
 msghash:=encode(sha256(convert_to(msg,'UTF8')),'hex');
 SELECT * INTO old_row FROM careerops.cv_artifacts WHERE tenant_id=t AND application_id=a AND documentary_version=dv;
 IF FOUND THEN
  IF old_row.qualification_version<>qv OR old_row.fact_ids<>ids OR old_row.cv_sha256<>cvhash OR old_row.message_sha256<>msghash THEN
   RAISE EXCEPTION 'artifact retry conflict; review required'; END IF;
 ELSE
  INSERT INTO careerops.cv_artifacts(tenant_id,application_id,documentary_version,qualification_version,fact_ids,pdf,message,cv_sha256,message_sha256)
  VALUES(t,a,dv,qv,ids,content,msg,cvhash,msghash);
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'cv_artifacts_stored',a::text);
 END IF;
 RETURN jsonb_build_object('cv_sha256',cvhash,'message_sha256',msghash,'requires_review',true,'applications_sent',0);
END $$;
REVOKE ALL ON careerops.cv_artifacts FROM PUBLIC,careerops_runtime;
REVOKE ALL ON FUNCTION careerops.store_cv_artifacts(uuid,bigint,integer,integer,jsonb,bytea,text) FROM PUBLIC,careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.store_cv_artifacts(uuid,bigint,integer,integer,jsonb,bytea,text) TO careerops_runtime;

INSERT INTO careerops.schema_migrations(version) VALUES(3);
COMMIT;
 AND cv_sha256=encode(sha256(pdf),'hex')),
 message_sha256 text GENERATED ALWAYS AS (encode(sha256(convert_to(message,'UTF8')),'hex')) STORED,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,application_id,documentary_version),
 FOREIGN KEY(tenant_id,application_id) REFERENCES careerops.applications(tenant_id,id),
 FOREIGN KEY(tenant_id,documentary_version) REFERENCES careerops.cv_documents(tenant_id,version),
 FOREIGN KEY(tenant_id,qualification_version) REFERENCES careerops.profiles(tenant_id,version)
);
CREATE FUNCTION careerops.store_cv_artifacts(t uuid,a bigint,dv integer,qv integer,ids jsonb,content bytea,msg text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE p careerops.tenants%ROWTYPE; old_row careerops.cv_artifacts%ROWTYPE; doc jsonb; cvhash text; msghash text;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'READ COMMITTED required'; END IF;
 SELECT * INTO p FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND OR p.emergency_stop OR p.mode<>'simulation' OR p.live_consent THEN RAISE EXCEPTION 'simulation disabled'; END IF;
 IF NOT EXISTS(SELECT 1 FROM careerops.applications WHERE tenant_id=t AND id=a AND profile_version=qv) OR
 qv IS DISTINCT FROM (SELECT max(version) FROM careerops.profiles WHERE tenant_id=t AND approved) THEN
  RAISE EXCEPTION 'approved application profile required'; END IF;
 SELECT data INTO doc FROM careerops.cv_documents WHERE tenant_id=t AND approved AND version=dv
 AND version=(SELECT max(version) FROM careerops.cv_documents WHERE tenant_id=t AND approved);
 IF NOT FOUND THEN RAISE EXCEPTION 'latest approved document required'; END IF;
 IF jsonb_typeof(ids) IS DISTINCT FROM 'array' OR jsonb_array_length(ids) NOT BETWEEN 1 AND 30 THEN RAISE EXCEPTION 'invalid selected facts'; END IF;
 IF (SELECT count(DISTINCT value) FROM jsonb_array_elements(ids))<>jsonb_array_length(ids) OR EXISTS(
  SELECT 1 FROM jsonb_array_elements(ids) AS selected(value)
  WHERE jsonb_typeof(selected.value)<>'string' OR NOT EXISTS(
   SELECT 1 FROM jsonb_array_elements(doc->'facts') AS fact(value)
   WHERE fact.value->'id'=selected.value AND fact.value->'approved'='true'::jsonb
  )
 ) THEN RAISE EXCEPTION 'unapproved or duplicate selected fact'; END IF;
 IF content IS NULL OR octet_length(content) NOT BETWEEN 8 AND 2097152 OR substring(content FROM 1 FOR 5)<>convert_to('%PDF-','UTF8')
 OR msg IS NULL OR octet_length(msg) NOT BETWEEN 1 AND 32768 THEN RAISE EXCEPTION 'invalid artifact payload'; END IF;
 cvhash:=encode(sha256(content),'hex');
 msghash:=encode(sha256(convert_to(msg,'UTF8')),'hex');
 SELECT * INTO old_row FROM careerops.cv_artifacts WHERE tenant_id=t AND application_id=a AND documentary_version=dv;
 IF FOUND THEN
  IF old_row.qualification_version<>qv OR old_row.fact_ids<>ids OR old_row.cv_sha256<>cvhash OR old_row.message_sha256<>msghash THEN
   RAISE EXCEPTION 'artifact retry conflict; review required'; END IF;
 ELSE
  INSERT INTO careerops.cv_artifacts(tenant_id,application_id,documentary_version,qualification_version,fact_ids,pdf,message)
  VALUES(t,a,dv,qv,ids,content,msg);
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'cv_artifacts_stored',a::text);
 END IF;
 RETURN jsonb_build_object('cv_sha256',cvhash,'message_sha256',msghash,'requires_review',true,'applications_sent',0);
END $$;
REVOKE ALL ON careerops.cv_artifacts FROM PUBLIC,careerops_runtime;
REVOKE ALL ON FUNCTION careerops.store_cv_artifacts(uuid,bigint,integer,integer,jsonb,bytea,text) FROM PUBLIC,careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.store_cv_artifacts(uuid,bigint,integer,integer,jsonb,bytea,text) TO careerops_runtime;

INSERT INTO careerops.schema_migrations(version) VALUES(3);
COMMIT;
 AND message_sha256=encode(sha256(convert_to(message,'UTF8')),'hex')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,application_id,documentary_version),
 FOREIGN KEY(tenant_id,application_id) REFERENCES careerops.applications(tenant_id,id),
 FOREIGN KEY(tenant_id,documentary_version) REFERENCES careerops.cv_documents(tenant_id,version),
 FOREIGN KEY(tenant_id,qualification_version) REFERENCES careerops.profiles(tenant_id,version)
);
CREATE FUNCTION careerops.store_cv_artifacts(t uuid,a bigint,dv integer,qv integer,ids jsonb,content bytea,msg text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE p careerops.tenants%ROWTYPE; old_row careerops.cv_artifacts%ROWTYPE; doc jsonb; cvhash text; msghash text;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'READ COMMITTED required'; END IF;
 SELECT * INTO p FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND OR p.emergency_stop OR p.mode<>'simulation' OR p.live_consent THEN RAISE EXCEPTION 'simulation disabled'; END IF;
 IF NOT EXISTS(SELECT 1 FROM careerops.applications WHERE tenant_id=t AND id=a AND profile_version=qv) OR
 qv IS DISTINCT FROM (SELECT max(version) FROM careerops.profiles WHERE tenant_id=t AND approved) THEN
  RAISE EXCEPTION 'approved application profile required'; END IF;
 SELECT data INTO doc FROM careerops.cv_documents WHERE tenant_id=t AND approved AND version=dv
 AND version=(SELECT max(version) FROM careerops.cv_documents WHERE tenant_id=t AND approved);
 IF NOT FOUND THEN RAISE EXCEPTION 'latest approved document required'; END IF;
 IF jsonb_typeof(ids) IS DISTINCT FROM 'array' OR jsonb_array_length(ids) NOT BETWEEN 1 AND 30 THEN RAISE EXCEPTION 'invalid selected facts'; END IF;
 IF (SELECT count(DISTINCT value) FROM jsonb_array_elements(ids))<>jsonb_array_length(ids) OR EXISTS(
  SELECT 1 FROM jsonb_array_elements(ids) AS selected(value)
  WHERE jsonb_typeof(selected.value)<>'string' OR NOT EXISTS(
   SELECT 1 FROM jsonb_array_elements(doc->'facts') AS fact(value)
   WHERE fact.value->'id'=selected.value AND fact.value->'approved'='true'::jsonb
  )
 ) THEN RAISE EXCEPTION 'unapproved or duplicate selected fact'; END IF;
 IF content IS NULL OR octet_length(content) NOT BETWEEN 8 AND 2097152 OR substring(content FROM 1 FOR 5)<>convert_to('%PDF-','UTF8')
 OR msg IS NULL OR octet_length(msg) NOT BETWEEN 1 AND 32768 THEN RAISE EXCEPTION 'invalid artifact payload'; END IF;
 cvhash:=encode(sha256(content),'hex');
 msghash:=encode(sha256(convert_to(msg,'UTF8')),'hex');
 SELECT * INTO old_row FROM careerops.cv_artifacts WHERE tenant_id=t AND application_id=a AND documentary_version=dv;
 IF FOUND THEN
  IF old_row.qualification_version<>qv OR old_row.fact_ids<>ids OR old_row.cv_sha256<>cvhash OR old_row.message_sha256<>msghash THEN
   RAISE EXCEPTION 'artifact retry conflict; review required'; END IF;
 ELSE
  INSERT INTO careerops.cv_artifacts(tenant_id,application_id,documentary_version,qualification_version,fact_ids,pdf,message)
  VALUES(t,a,dv,qv,ids,content,msg);
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'cv_artifacts_stored',a::text);
 END IF;
 RETURN jsonb_build_object('cv_sha256',cvhash,'message_sha256',msghash,'requires_review',true,'applications_sent',0);
END $$;
REVOKE ALL ON careerops.cv_artifacts FROM PUBLIC,careerops_runtime;
REVOKE ALL ON FUNCTION careerops.store_cv_artifacts(uuid,bigint,integer,integer,jsonb,bytea,text) FROM PUBLIC,careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.store_cv_artifacts(uuid,bigint,integer,integer,jsonb,bytea,text) TO careerops_runtime;

INSERT INTO careerops.schema_migrations(version) VALUES(3);
COMMIT;
 AND cv_sha256=encode(sha256(pdf),'hex')),
 message_sha256 text GENERATED ALWAYS AS (encode(sha256(convert_to(message,'UTF8')),'hex')) STORED,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,application_id,documentary_version),
 FOREIGN KEY(tenant_id,application_id) REFERENCES careerops.applications(tenant_id,id),
 FOREIGN KEY(tenant_id,documentary_version) REFERENCES careerops.cv_documents(tenant_id,version),
 FOREIGN KEY(tenant_id,qualification_version) REFERENCES careerops.profiles(tenant_id,version)
);
CREATE FUNCTION careerops.store_cv_artifacts(t uuid,a bigint,dv integer,qv integer,ids jsonb,content bytea,msg text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE p careerops.tenants%ROWTYPE; old_row careerops.cv_artifacts%ROWTYPE; doc jsonb; cvhash text; msghash text;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'READ COMMITTED required'; END IF;
 SELECT * INTO p FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND OR p.emergency_stop OR p.mode<>'simulation' OR p.live_consent THEN RAISE EXCEPTION 'simulation disabled'; END IF;
 IF NOT EXISTS(SELECT 1 FROM careerops.applications WHERE tenant_id=t AND id=a AND profile_version=qv) OR
 qv IS DISTINCT FROM (SELECT max(version) FROM careerops.profiles WHERE tenant_id=t AND approved) THEN
  RAISE EXCEPTION 'approved application profile required'; END IF;
 SELECT data INTO doc FROM careerops.cv_documents WHERE tenant_id=t AND approved AND version=dv
 AND version=(SELECT max(version) FROM careerops.cv_documents WHERE tenant_id=t AND approved);
 IF NOT FOUND THEN RAISE EXCEPTION 'latest approved document required'; END IF;
 IF jsonb_typeof(ids) IS DISTINCT FROM 'array' OR jsonb_array_length(ids) NOT BETWEEN 1 AND 30 THEN RAISE EXCEPTION 'invalid selected facts'; END IF;
 IF (SELECT count(DISTINCT value) FROM jsonb_array_elements(ids))<>jsonb_array_length(ids) OR EXISTS(
  SELECT 1 FROM jsonb_array_elements(ids) AS selected(value)
  WHERE jsonb_typeof(selected.value)<>'string' OR NOT EXISTS(
   SELECT 1 FROM jsonb_array_elements(doc->'facts') AS fact(value)
   WHERE fact.value->'id'=selected.value AND fact.value->'approved'='true'::jsonb
  )
 ) THEN RAISE EXCEPTION 'unapproved or duplicate selected fact'; END IF;
 IF content IS NULL OR octet_length(content) NOT BETWEEN 8 AND 2097152 OR substring(content FROM 1 FOR 5)<>convert_to('%PDF-','UTF8')
 OR msg IS NULL OR octet_length(msg) NOT BETWEEN 1 AND 32768 THEN RAISE EXCEPTION 'invalid artifact payload'; END IF;
 cvhash:=encode(sha256(content),'hex');
 msghash:=encode(sha256(convert_to(msg,'UTF8')),'hex');
 SELECT * INTO old_row FROM careerops.cv_artifacts WHERE tenant_id=t AND application_id=a AND documentary_version=dv;
 IF FOUND THEN
  IF old_row.qualification_version<>qv OR old_row.fact_ids<>ids OR old_row.cv_sha256<>cvhash OR old_row.message_sha256<>msghash THEN
   RAISE EXCEPTION 'artifact retry conflict; review required'; END IF;
 ELSE
  INSERT INTO careerops.cv_artifacts(tenant_id,application_id,documentary_version,qualification_version,fact_ids,pdf,message)
  VALUES(t,a,dv,qv,ids,content,msg);
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'cv_artifacts_stored',a::text);
 END IF;
 RETURN jsonb_build_object('cv_sha256',cvhash,'message_sha256',msghash,'requires_review',true,'applications_sent',0);
END $$;
REVOKE ALL ON careerops.cv_artifacts FROM PUBLIC,careerops_runtime;
REVOKE ALL ON FUNCTION careerops.store_cv_artifacts(uuid,bigint,integer,integer,jsonb,bytea,text) FROM PUBLIC,careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.store_cv_artifacts(uuid,bigint,integer,integer,jsonb,bytea,text) TO careerops_runtime;

INSERT INTO careerops.schema_migrations(version) VALUES(3);
COMMIT;
