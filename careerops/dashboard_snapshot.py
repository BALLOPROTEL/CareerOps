"""Read-only, aggregate simulation status; no personal data or control changes."""
from dataclasses import dataclass,asdict
from datetime import date

@dataclass(frozen=True)
class DashboardSnapshot:
    quota_day: str
    timezone: str
    mode: str
    emergency_stop: bool
    daily_limit: int
    reservations_simulated_today: int
    remaining_simulation_quota: int
    simulation_reservations_allowed: bool
    applications_sent_by_careerops: int
    alerts: tuple[str,...]
    automation_rate: float|None=None
    submission_rate: float|None=None
    recruiter_response_rate: float|None=None
    provider_cost: float|None=None

    def as_dict(self):
        return asdict(self)

def read_dashboard(repository):
    """Use the existing tenant-scoped SQL API. No writes or external calls.

    Counts describe this platform, not the existing ChatGPT automation.
    A reservation is not a completed simulation or a submitted application.
    Unmeasured metrics stay null. The dashboard never authorizes an action.
    """
    raw=repository.simulation_status()
    fields={"mode","emergency_stop","daily_limit","quota_day","simulated_today","applications_sent"}
    if not isinstance(raw,dict) or set(raw)!=fields:
        raise ValueError("Invalid simulation status")
    if raw["mode"]!="simulation" or type(raw["emergency_stop"]) is not bool:
        raise ValueError("Unsupported or invalid mode")
    limit=raw["daily_limit"]
    reserved=raw["simulated_today"]
    sent=raw["applications_sent"]
    if type(limit) is not int or not 1<=limit<=10 or type(reserved) is not int or reserved<0:
        raise ValueError("Invalid quota counters")
    if type(sent) is not int or sent!=0:
        raise ValueError("Invalid simulation submission counter")
    day=raw["quota_day"]
    if not isinstance(day,str) or date.fromisoformat(day).isoformat()!=day:
        raise ValueError("Invalid quota date")
    stop=raw["emergency_stop"]
    remaining=max(0,limit-reserved)
    alerts=["SIMULATION_ONLY"]
    if stop: alerts.append("EMERGENCY_STOP_ACTIVE")
    if not remaining: alerts.append("SIMULATION_QUOTA_EXHAUSTED")
    if reserved>limit: alerts.append("SIMULATION_QUOTA_ABOVE_CURRENT_LIMIT")
    return DashboardSnapshot(day,"Europe/Paris","simulation",stop,limit,reserved,remaining,
                             not stop and remaining>0,0,tuple(alerts))
