"""CI-only native n8n orchestration against two exact container peers.

No live data, workflow publication, credentials or application dispatch.
Uses the #52 isolated bootstrap, native credential import/export and CLI.
"""
import json
import re
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from scripts.ci_joint_bridge_fixture import BRIDGE_HOST
from scripts.ci_review_n8n_fixture import (
    BOOT_READY_JS, BOOT_STOP_JS, CREDENTIAL_ID, CREDENTIAL_NAME, ENV, HOST,
    INACTIVE_EXPORT_JS, MARKERS, PIN, ROUTE_JS, SHELL, TLS_ERRORS,
    owner_bootstrap_hash,
)

STATUS_ID = "careeropsStatusCI"
STATUS_NAME = "Synthetic status CI"
BLOCKED = "CAREEROPS_JOINT_GATE_BLOCKED"
REVIEWED = "CAREEROPS_JOINT_REVIEW_EXACT"
DENIED = "CAREEROPS_JOINT_REVIEW_DENIED"
INVALID = "CAREEROPS_JOINT_RESPONSE_INVALID"
PROOFS = {BLOCKED, REVIEWED, DENIED}
EXPORT_JS = Path("scripts/ci-joint-n8n-export.js")
CASES = ("stopped", "allowed", "statusbad", "reviewbad", "statusuntrusted",
         "reviewuntrusted", "quota", "stoprestored")


def exact_response(code, body):
    if type(code) is not int or type(body) is not dict:
        raise ValueError("Invalid fixture response")
    checks = [f"$json.statusCode === {code}", "$json.body !== null",
              'typeof $json.body === "object"', "!Array.isArray($json.body)",
              f"Object.keys($json.body).length === {len(body)}"]
    for key, value in body.items():
        if not re.fullmatch(r"[a-z_]+", key) or type(value) not in (str, bool, int):
            raise ValueError("Invalid fixture field")
        checks.append(f"$json.body.{key} === {json.dumps(value)}")
    return "={{ " + " && ".join(checks) + " }}"


GATE = ('={{ $json.statusCode === 200 && $json.body.mode === "simulation" && '
        '$json.body.emergency_stop === false && Number.isInteger($json.body.daily_limit) && '
        '$json.body.daily_limit >= 1 && $json.body.daily_limit <= 10 && '
        'Number.isInteger($json.body.simulated_today) && $json.body.simulated_today >= 0 && '
        '$json.body.simulated_today < $json.body.daily_limit && $json.body.applications_sent === 0 }}')


def joint_workflow(case, status_code, status_body, review_code, review_body):
    if case not in CASES or status_code not in (200, 401) or review_code not in (200, 401):
        raise ValueError("Invalid joint fixture")
    def node(name, kind, version, x, y, parameters):
        return {"id": str(uuid5(NAMESPACE_URL, "careerops-joint-ci/" + name)), "name": name,
                "type": "n8n-nodes-base." + kind, "typeVersion": version,
                "position": [x, y], "parameters": parameters}

    def request(name, method, url, credential_id, credential_name, x):
        item = node(name, "httpRequest", 4.2, x, 0, {
            "method": method, "url": url, "authentication": "genericCredentialType",
            "genericAuthType": "httpHeaderAuth",
            "options": {"timeout": 15000, "redirect": {"redirect": {"followRedirects": False}},
                        "response": {"response": {"fullResponse": True, "neverError": True,
                                                  "responseFormat": "json"}}}})
        item["credentials"] = {"httpHeaderAuth": {"id": credential_id, "name": credential_name}}
        return item

    def condition(name, expr, x):
        return node(name, "if", 2.2, x, 0, {"conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
            "conditions": [{"id": name.lower().replace(" ", "-"), "leftValue": expr, "rightValue": "",
                            "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
            "combinator": "and"}, "options": {}})

    def proof(name, marker, x, y):
        return node(name, "set", 3.4, x, y, {"mode": "raw",
                    "jsonOutput": json.dumps({"proof": marker}), "options": {}})

    def edge(name):
        return {"node": name, "type": "main", "index": 0}

    nodes = [
        node("Manual fixture", "manualTrigger", 1, 0, 0, {}),
        request("Status HTTPS", "GET", "https://" + BRIDGE_HOST + ":8443/v1/simulation-status",
                STATUS_ID, STATUS_NAME, 200),
        condition("Exact status", exact_response(status_code, status_body), 400),
        condition("Gate permits review", GATE, 600),
        request("Review HTTPS", "POST", "https://" + HOST + ":8444/v1/review-batch",
                CREDENTIAL_ID, CREDENTIAL_NAME, 800),
        condition("Exact review", exact_response(review_code, review_body), 1000),
        proof("Gate blocked", BLOCKED, 800, 200),
        proof("Review observed", REVIEWED if review_code == 200 else DENIED, 1200, 0),
        node("Unexpected response", "stopAndError", 1, 1200, 250, {"errorMessage": INVALID}),
    ]
    connections = {
        "Manual fixture": {"main": [[edge("Status HTTPS")]]},
        "Status HTTPS": {"main": [[edge("Exact status")]]},
        "Exact status": {"main": [[edge("Gate permits review")], [edge("Unexpected response")]]},
        "Gate permits review": {"main": [[edge("Review HTTPS")], [edge("Gate blocked")]]},
        "Review HTTPS": {"main": [[edge("Exact review")]]},
        "Exact review": {"main": [[edge("Review observed")], [edge("Unexpected response")]]},
    }
    return {"id": "careeropsjoint" + case, "name": "CI only joint — " + case, "active": False,
            "nodes": nodes, "connections": connections,
            "settings": {"executionOrder": "v1", "saveDataErrorExecution": "none",
                         "saveDataSuccessExecution": "none", "saveManualExecutions": False}}


def verify_joint_execution(require, expected, result):
    found = [line for line in result.stdout.splitlines() if line in MARKERS]
    require(found == list(MARKERS), "Joint n8n credential proof incomplete")
    execution = result.stdout.split("PASS_EXECUTE_START\n", 1)[-1]
    require(INVALID not in execution, "Joint n8n unexpected response")
    if expected is None:
        require(result.returncode != 0 and re.search(TLS_ERRORS["untrusted"], execution, re.I)
                and not any(marker in execution for marker in PROOFS), "Joint n8n TLS refusal not proven")
    else:
        require(expected in PROOFS and result.returncode == 0
                and re.search(r'"proof"\s*:\s*"' + re.escape(expected) + r'"', execution)
                and not any(marker in execution for marker in PROOFS - {expected}),
                "Joint n8n exact branch not proven")


def scenario_plan(case, snapshot, expected_review):
    if case not in CASES:
        raise ValueError("Invalid joint case")
    code, body = (401, {"error": "unauthorized"}) if case == "statusbad" else (200, snapshot)
    review_code, review_body = (401, {"error": "unauthorized"}) if case == "reviewbad" else (200, expected_review)
    expected = (None if case in ("statusuntrusted", "reviewuntrusted") else
                BLOCKED if case in ("stopped", "quota", "stoprestored", "statusbad") else
                DENIED if case == "reviewbad" else REVIEWED)
    # Blocked scenarios trust ONLY the status CA: an unintended review call
    # cannot produce a successful proof. Positive scenarios trust both.
    trust = (("review",) if case == "statusuntrusted" else
             ("bridge", "review") if case in ("allowed", "reviewbad") else ("bridge",))
    return code, body, review_code, review_body, expected, trust


def run_joint_fixture(docker, require, case, root, app_network, bridge_ip, review_ip, peer_ids,
                      bridge_ca, review_ca, bridge_token, review_token, n8n_id, snapshot, expected_review):
    require(case in CASES and bridge_token != review_token and len(peer_ids) == 2,
            "Invalid joint fixture inputs")
    require(bridge_ca.read_bytes() != review_ca.read_bytes(), "Shared fixture CA")
    code, body, review_code, review_body, expected, trust = scenario_plan(case, snapshot, expected_review)
    auth_status, auth_review = bridge_token, review_token
    if case == "statusbad":
        auth_status, auth_review = review_token, bridge_token
    elif case == "reviewbad":
        auth_review = secrets.token_urlsafe(32)
    require(auth_status != auth_review, "Shared n8n credential")
    credential = [
        {"id": STATUS_ID, "name": STATUS_NAME, "type": "httpHeaderAuth",
         "data": {"name": "Authorization", "value": "Bearer " + auth_status}},
        {"id": CREDENTIAL_ID, "name": CREDENTIAL_NAME, "type": "httpHeaderAuth",
         "data": {"name": "Authorization", "value": "Bearer " + auth_review}},
    ]
    fixture = joint_workflow(case, code, body, review_code, review_body)
    ca_paths = [{"bridge": bridge_ca, "review": review_ca}[item] for item in trust]
    name = "careerops-joint-ci-n8n-" + case
    require(docker("joint n8n preflight", "container", "inspect", name, check=False).returncode != 0,
            "Existing joint n8n fixture")
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", n8n_id)
            and docker("exact joint n8n image", "image", "inspect", "--format", "{{.Id}}", PIN).stdout.strip() == n8n_id,
            "Joint n8n image changed")
    net_before = json.loads(docker("joint n8n endpoint preflight", "network", "inspect", app_network).stdout)[0]
    require(net_before["Internal"] and set(net_before.get("Containers") or {}) == peer_ids,
            "Unexpected joint app endpoint")
    with TemporaryDirectory(dir=root) as tmp:
        fixture_path = Path(tmp) / "workflow.json"
        raw = json.dumps(fixture)
        require(not any(value in raw for value in (bridge_token, review_token, auth_status, auth_review)),
                "Inline joint credential")
        fixture_path.write_text(raw, encoding="utf-8")
        fixture_path.chmod(0o444)
        bundle = Path(tmp) / "trust.pem"
        bundle.write_bytes(b"\n".join(p.read_bytes() for p in ca_paths) + b"\n")
        bundle.chmod(0o444)
        args = ["run", "--rm", "--pull", "never", "--name", name,
                "--label", "careerops.review-ci=synthetic-n8n-joint", "--network", app_network,
                "--add-host", f"{BRIDGE_HOST}:{bridge_ip}", "--add-host", f"{HOST}:{review_ip}",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--log-driver", "none",
                "--memory", "1024m", "--pids-limit", "256", "--ulimit", "core=0:0",
                "--user", "1000:1000", "--read-only",
                "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,uid=1000,gid=1000,mode=0700",
                "--tmpfs", "/home/node/.n8n:rw,nosuid,nodev,noexec,uid=1000,gid=1000,mode=0700",
                "--tmpfs", "/home/node/.cache:rw,nosuid,nodev,noexec,uid=1000,gid=1000,mode=0700",
                "-i", "--mount", f"type=bind,source={fixture_path},target=/fixtures/workflow.json,readonly",
                "--mount", f"type=bind,source={bundle},target=/fixtures/joint-ca.pem,readonly",
                "-e", "NODE_EXTRA_CA_CERTS=/fixtures/joint-ca.pem"]
        env = dict(ENV)
        env["N8N_INSTANCE_OWNER_PASSWORD_HASH"] = owner_bootstrap_hash(require)
        for key, value in env.items():
            args += ["-e", key + "=" + value]
        try:
            result = docker("execute native joint n8n fixture", *args, "--entrypoint", "sh", PIN,
                            "-ec", SHELL, "sh", ROUTE_JS, INACTIVE_EXPORT_JS + EXPORT_JS.read_text(),
                            fixture["id"], BOOT_READY_JS, BOOT_STOP_JS,
                            data=json.dumps(credential), check=False, timeout=180)
        finally:
            residual = docker("joint n8n residual", "container", "inspect", name, check=False)
            if residual.returncode == 0:
                info = json.loads(residual.stdout)[0]
                require(info["Config"]["Labels"].get("careerops.review-ci") == "synthetic-n8n-joint",
                        "Unexpected joint fixture owner")
                docker("remove joint residual", "rm", "-f", info["Id"])
            net_after = json.loads(docker("joint n8n endpoint cleanup", "network", "inspect", app_network).stdout)[0]
            require(net_after.get("Containers") == net_before.get("Containers"),
                    "Unexpected joint endpoint after fixture")
    found = [line for line in result.stdout.splitlines() if line in MARKERS]
    print(f"joint n8n fixture {case}: rc={result.returncode}, stages={','.join(found)}", flush=True)
    verify_joint_execution(require, expected, result)
    print("PASS: native joint n8n two encrypted credentials, inactive workflow, exact branch " + case, flush=True)


def native_joint_scenarios(require, set_controls, status, fingerprint, run_case):
    for case, stop, limit in (("stopped", True, 2), ("allowed", False, 2),
                              ("statusbad", False, 2), ("reviewbad", False, 2),
                              ("statusuntrusted", False, 2), ("reviewuntrusted", False, 2),
                              ("quota", False, 1), ("stoprestored", True, 1)):
        set_controls(stop, limit)
        before = fingerprint()
        snapshot = status()
        require(snapshot["mode"] == "simulation" and snapshot["emergency_stop"] is stop
                and snapshot["daily_limit"] == limit and snapshot["simulated_today"] == 1
                and snapshot["applications_sent"] == 0, "Unexpected native joint fixture state")
        run_case(case, snapshot)
        require(fingerprint() == before, "Native joint n8n changed business data")
    print("PASS: native joint n8n orchestration, quota and stop restored, zero new reservations or submissions", flush=True)
