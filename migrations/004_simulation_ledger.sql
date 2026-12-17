-- J05 simulation ledger, not proof of submission.
BEGIN;
DO $guard$ BEGIN
 IF current_database() <> 'careerops' THEN RAISE EXCEPTION 'Dedicated careerops database required'; END IF;
 IF (SELECT array_agg(version ORDER BY version) FROM careerops.schema_migrations) IS DISTINCT FROM ARRAY[1,2,3] THEN
  RAISE EXCEPTION 'Expected migrations 001 through 003'; END IF;
END $guard$;
CREATE TABLE careerops.simulation_ledger(
 tenant_id uuid NOT NULL,
 application_id bigint NOT NULL,
 reservation_id uuid NOT NULL,
 documentary_version integer NOT NULL,
 cv_sha256 text NOT NULL CHECK(length(cv_sha256)=64),
 message_sha256 text NOT NULL CHECK(length(message_sha256)=64),
 status text NOT NULL DEFAULT 'SIMULATED_NOT_SENT' CHECK(status='SIMULATED_NOT_SENT'),
 recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(tenant_id,application_id),
 UNIQUE(tenant_id,reservation_id),
 FOREIGN KEY(tenant_id,reservation_id) REFERENCES careerops.reservations(tenant_id,request_id),
 FOREIGN KEY(tenant_id,application_id,documentary_version) REFERENCES careerops.cv_artifacts(tenant_id,application_id,documentary_version)
);
CREATE FUNCTION careerops.record_simulated_delivery(t uuid,a bigint,r uuid,dv integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE p careerops.tenants%ROWTYPE; existing careerops.simulation_ledger%ROWTYPE; artifact careerops.cv_artifacts%ROWTYPE;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' THEN RAISE EXCEPTION 'READ COMMITTED required'; END IF;
 SELECT * INTO p FROM careerops.tenants WHERE id=t FOR UPDATE;
 IF NOT FOUND OR p.emergency_stop OR p.mode<>'simulation' OR p.live_consent THEN RAISE EXCEPTION 'simulation disabled'; END IF;
 IF NOT EXISTS(SELECT 1 FROM careerops.reservations WHERE tenant_id=t AND application_id=a AND request_id=r AND outcome='simulated' AND mode='simulation') THEN
  RAISE EXCEPTION 'matching simulated reservation required'; END IF;
 SELECT * INTO artifact FROM careerops.cv_artifacts WHERE tenant_id=t AND application_id=a AND documentary_version=dv;
 IF NOT FOUND THEN RAISE EXCEPTION 'matching stored artifact required'; END IF;
 SELECT * INTO existing FROM careerops.simulation_ledger WHERE tenant_id=t AND application_id=a;
 IF FOUND THEN
  IF existing.reservation_id<>r OR existing.documentary_version<>dv OR existing.cv_sha256<>artifact.cv_sha256 OR existing.message_sha256<>artifact.message_sha256 THEN
   RAISE EXCEPTION 'ledger retry conflict'; END IF;
 ELSE
  INSERT INTO careerops.simulation_ledger(tenant_id,application_id,reservation_id,documentary_version,cv_sha256,message_sha256)
  VALUES(t,a,r,dv,artifact.cv_sha256,artifact.message_sha256) RETURNING * INTO existing;
  INSERT INTO careerops.audit(tenant_id,event,object_id) VALUES(t,'simulation_delivery_recorded',a::text);
 END IF;
 RETURN jsonb_build_object('status',existing.status,'cv_sha256',existing.cv_sha256,'message_sha256',existing.message_sha256,'recorded_at',existing.recorded_at,'applications_sent',0);
END $$;
REVOKE ALL ON careerops.simulation_ledger FROM PUBLIC,careerops_runtime;
REVOKE ALL ON FUNCTION careerops.record_simulated_delivery(uuid,bigint,uuid,integer) FROM PUBLIC,careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.record_simulated_delivery(uuid,bigint,uuid,integer) TO careerops_runtime;
-- Restricted read model: no PDF, message or candidate contact exported.
CREATE FUNCTION careerops.simulation_ledger_page(t uuid,after_id bigint,page_size integer) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,careerops AS $$
DECLARE result jsonb;
BEGIN
 IF after_id IS NULL OR after_id<0 OR page_size IS NULL OR page_size NOT BETWEEN 1 AND 100 THEN RAISE EXCEPTION 'invalid page'; END IF;
 SELECT coalesce(jsonb_agg(to_jsonb(row_data) ORDER BY row_data.application_id),'[]'::jsonb) INTO result FROM (
  SELECT l.application_id,l.reservation_id,o.employer,o.title,l.status,l.recorded_at,l.cv_sha256,l.message_sha256
  FROM careerops.simulation_ledger l
  JOIN careerops.applications a ON a.tenant_id=l.tenant_id AND a.id=l.application_id
  JOIN careerops.offers o ON o.tenant_id=a.tenant_id AND o.id=a.offer_id
  WHERE l.tenant_id=t AND l.application_id>after_id
  ORDER BY l.application_id LIMIT page_size
 ) row_data;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION careerops.simulation_ledger_page(uuid,bigint,integer) FROM PUBLIC,careerops_runtime;
GRANT EXECUTE ON FUNCTION careerops.simulation_ledger_page(uuid,bigint,integer) TO careerops_runtime;
INSERT INTO careerops.schema_migrations(version) VALUES(4);
COMMIT;
