"""J02 trusted single-operator persistence adapter (DB-API connection).
No network sender, credentials or live-mode entry point. Caller owns transactions.
"""
import json
from datetime import date
from uuid import UUID
from careerops.domain import _normalise, offer_key


def profile_payload(data: dict) -> str:
    allowed = {"target_roles", "skills", "availability", "regions", "contract_types"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("Invalid profile fields")
    for field in ("target_roles", "skills"):
        values = data.get(field)
        if not isinstance(values, list) or not values or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError("Nonempty string list required")
    for field in ("regions", "contract_types"):
        if field in data and (not isinstance(data[field], list) or not all(isinstance(v, str) and v.strip() for v in data[field])):
            raise ValueError("Invalid preference list")
    value = data.get("availability")
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("ISO availability date required")
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


class Repository:
    def __init__(self, connection, tenant_id):
        self.connection = connection
        self.tenant_id = str(UUID(str(tenant_id)))

    def _scalar(self, statement, params):
        with self.connection.cursor() as cursor:
            cursor.execute(statement, params)
            return cursor.fetchone()[0]

    def draft_profile(self, data):
        return self._scalar("SELECT careerops.put_profile(%s::uuid,%s::jsonb)", (self.tenant_id, profile_payload(data)))

    def ingest_offer(self, employer, title, reference, source, external_id):
        e, j, r = map(_normalise, (employer, title, reference))
        key = offer_key(self.tenant_id, e, j, r)
        if not source.strip() or not external_id.strip():
            raise ValueError("Missing source identity")
        return self._scalar("SELECT careerops.ingest_offer(%s::uuid,%s,%s,%s,%s,%s,%s)", (self.tenant_id,key,e,j,r,source.strip(),external_id.strip()))

    def prepare(self, offer_id, profile_version, channel):
        return self._scalar("SELECT careerops.prepare_application(%s::uuid,%s::bigint,%s::integer,%s)", (self.tenant_id,offer_id,profile_version,channel))

    def reserve_simulation(self, application_id, request_id):
        return self._scalar("SELECT careerops.reserve_simulation(%s::uuid,%s::bigint,%s::uuid)", (self.tenant_id,application_id,str(UUID(str(request_id)))))

    def approved_profile(self):
        return self._scalar("SELECT careerops.approved_profile(%s::uuid)", (self.tenant_id,))

    def simulation_status(self):
        return self._scalar("SELECT careerops.simulation_status(%s::uuid)", (self.tenant_id,))

    def observe(self, offer, profile_version, qualification):
        """Persist a trusted parsed observation and its qualification atomically.
        Does not authorize collection, reserve quota or send an application.
        """
        e,j,r=map(_normalise,(offer.employer,offer.title,offer.reference))
        key=offer_key(self.tenant_id,e,j,r)
        return self._scalar(
            "SELECT careerops.observe_offer(%s::uuid,%s,%s,%s,%s,%s,%s,%s::integer,%s,%s,%s,%s,%s::integer,%s,%s::jsonb,%s::jsonb)",
            (self.tenant_id,key,e,j,r,offer.source,offer.external_id,profile_version,
             offer.url,offer.description,offer.location,offer.contract,qualification.score,
             qualification.decision,json.dumps(qualification.reasons),json.dumps(qualification.matched_skills)))
