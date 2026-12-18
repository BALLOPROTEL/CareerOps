"""Generate isolated n8n workflow fixtures; never import into the VPS."""
import json
from pathlib import Path
import sys
import uuid

CASES = {
    "allowed": {"mode": "simulation", "emergency_stop": False, "applications_sent": 0, "daily_limit": 10, "simulated_today": 9},
    "stopped": {"mode": "simulation", "emergency_stop": True, "applications_sent": 0, "daily_limit": 10, "simulated_today": 0},
    "quota": {"mode": "simulation", "emergency_stop": False, "applications_sent": 0, "daily_limit": 10, "simulated_today": 10},
    "live": {"mode": "live", "emergency_stop": False, "applications_sent": 0, "daily_limit": 10, "simulated_today": 0},
    "malformed": {"mode": "simulation", "emergency_stop": "false", "applications_sent": 0, "daily_limit": 10, "simulated_today": 0},
    "sent": {"mode": "simulation", "emergency_stop": False, "applications_sent": 1, "daily_limit": 10, "simulated_today": 0},
}
GATE = "={{ $json.mode === 'simulation' && $json.emergency_stop === false && $json.applications_sent === 0 && Number.isInteger($json.daily_limit) && $json.daily_limit >= 1 && $json.daily_limit <= 10 && Number.isInteger($json.simulated_today) && $json.simulated_today >= 0 && $json.simulated_today < $json.daily_limit }}"
def node(name, kind, version, x, y, parameters):
    return {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, "careerops-ci/" + name)),
            "name": name, "type": "n8n-nodes-base." + kind, "typeVersion": version,
            "position": [x, y], "parameters": parameters}

def workflow(case, status):
    nodes = [
        node("Manual fixture", "manualTrigger", 1, 0, 0, {}),
        node("Synthetic status", "set", 3.4, 240, 0, {"mode": "raw", "jsonOutput": json.dumps(status), "options": {}}),
        node("Simulation gate", "if", 2.2, 480, 0, {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2}, "conditions": [{"id": "simulation-check", "leftValue": GATE, "rightValue": "", "operator": {"type": "boolean", "operation": "true", "singleValue": True}}], "combinator": "and"}, "options": {}}),
        node("Review only", "set", 3.4, 720, -100, {"mode": "raw", "jsonOutput": '{"result":"REVIEW_ONLY","applications_sent":0}', "options": {}}),
        node("Blocked", "stopAndError", 1, 720, 100, {"errorMessage": "CAREEROPS_GATE_BLOCKED"}),
    ]
    def edge(name):
        return {"node": name, "type": "main", "index": 0}
    return {"id": "careeropsci" + case, "name": "CI only — " + case, "active": False,
            "nodes": nodes, "connections": {
                "Manual fixture": {"main": [[edge("Synthetic status")]]},
                "Synthetic status": {"main": [[edge("Simulation gate")]]},
                "Simulation gate": {"main": [[edge("Review only")], [edge("Blocked")]]}},
            "settings": {"executionOrder": "v1", "saveDataErrorExecution": "none",
                         "saveDataSuccessExecution": "none", "saveManualExecutions": False}}
if __name__ == "__main__":
    directory = Path(sys.argv[1])
    for case, status in CASES.items():
        (directory / (case + ".json")).write_text(json.dumps(workflow(case, status)), encoding="utf-8")
