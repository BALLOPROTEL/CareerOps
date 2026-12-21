"""CI-only native n8n credentials and inactive manual review workflow.

Use the already qualified #41 bootstrap pattern; no live data or runtime
configuration, no execution outside the disposable exact-image harness.
"""
import json
import re
import secrets
import subprocess
from pathlib import Path
from time import sleep
from uuid import NAMESPACE_URL, uuid5


ROUTE_JS=r'''const fs=require("node:fs");
if(process.getuid()!==1000 || process.getgid()!==1000 || process.env.NODE_TLS_REJECT_UNAUTHORIZED==="0")process.exit(93);
const proc=fs.readFileSync("/proc/self/status","utf8");
if(!/^CapEff:\s+0+$/m.test(proc)||!/^NoNewPrivs:\s+1$/m.test(proc))process.exit(93);
const mounts=fs.readFileSync("/proc/self/mountinfo","utf8").split("\n").map(r=>r.split(" "));
if(!mounts.some(r=>r[4]==="/"&&r[5].split(",").includes("ro")))process.exit(93);
for(const path of ["/tmp","/home/node/.n8n","/home/node/.cache"]){
 if(!mounts.some(r=>r[4]===path&&r[r.indexOf("-")+1]==="tmpfs"))process.exit(93);
}
const rows=fs.readFileSync("/proc/net/route","utf8").trim().split("\n").slice(1);
if(rows.some(r=>r.trim().split(/\s+/)[1]==="00000000"))process.exit(93);
const v6=fs.existsSync("/proc/net/ipv6_route")?fs.readFileSync("/proc/net/ipv6_route","utf8").trim().split("\n"):[];
if(v6.some(r=>{const c=r.trim().split(/\s+/);return c[0]==="0".repeat(32)&&c[1]==="00"&&c[c.length-1]!=="lo";}))process.exit(93);
console.log("PASS_ISOLATED_UID_ROUTE");'''
BOOT_READY_JS=r'''const fs=require("node:fs");
const pid=Number(process.argv[1]);
function checkListen(){
 const entries=fs.readFileSync("/proc/net/tcp","utf8").trim().split("\n").slice(1).map(r=>r.trim().split(/\s+/)).filter(c=>c[3]==="0A" && c[1].endsWith(":162E"));
 const v6=(fs.existsSync("/proc/net/tcp6")?fs.readFileSync("/proc/net/tcp6","utf8"):"").trim().split("\n").slice(1).map(r=>r.trim().split(/\s+/)).filter(c=>c[3]==="0A" && c[1].endsWith(":162E"));
 if(entries.length!==1||entries[0][1]!=="0100007F:162E"||v6.length)throw Error("LISTENER_NOT_LOOPBACK");
}
(async()=>{for(let i=0;i<180;i++){
 try{process.kill(pid,0)}catch{process.exit(96)}
 let ok=false;
 try{const r=await fetch("http://127.0.0.1:5678/healthz/readiness",{signal:AbortSignal.timeout(1000)});ok=r.ok;await r.arrayBuffer()}catch{}
 if(ok){try{checkListen()}catch{process.exit(97)}console.log("PASS_BOOTSTRAP_READY_LOOPBACK");return;}
 await new Promise(r=>setTimeout(r,500))
}process.exit(98)})().catch(()=>process.exit(99));'''
BOOT_STOP_JS=r'''const fs=require("node:fs");
for(const path of ["/proc/net/tcp","/proc/net/tcp6"]){
 if(!fs.existsSync(path))continue;
 const rows=fs.readFileSync(path,"utf8").trim().split("\n").slice(1).map(r=>r.trim().split(/\s+/));
 if(rows.some(c=>c[3]==="0A" && (c[1].endsWith(":162E")||c[1].endsWith(":162F"))))process.exit(96)
}
console.log("PASS_BOOTSTRAP_STOPPED_BEFORE_SECRET");'''
SHELL=r'''umask 077
p=/home/node/.n8n
node -e "$1"
test -w "$p"
test ! -e "$p/database.sqlite"
test ! -e "$p/config"
# Initialize native n8n 3.x data-encryption key on first main startup.
# No workflow or credential exists, no HTTP token has been read from stdin.
# Only this loopback-bound disposable process is started.
n8n start </dev/null > "$p/bootstrap.log" 2>&1 &
bootpid=$!
cleanup_bootstrap() {
    kill -TERM "$bootpid" 2>/dev/null || true
    wait "$bootpid" 2>/dev/null || true
}
trap cleanup_bootstrap EXIT
if ! node -e "$4" "$bootpid"; then
    # Output bounded categories, never the log itself.
    if grep -qiE 'EROFS|read-only file system|EACCES|permission denied' "$p/bootstrap.log"; then echo DIAG_BOOTSTRAP_FILESYSTEM; fi
    if grep -qiE 'encryption key|encrypt' "$p/bootstrap.log"; then echo DIAG_BOOTSTRAP_ENCRYPTION; fi
    if grep -qiE 'owner|project' "$p/bootstrap.log"; then echo DIAG_BOOTSTRAP_OWNER; fi
    if grep -qiE 'EADDRINUSE|address already in use' "$p/bootstrap.log"; then echo DIAG_BOOTSTRAP_PORT; fi
    if grep -qiE 'runner|broker' "$p/bootstrap.log"; then echo DIAG_BOOTSTRAP_RUNNER; fi
    exit 96
fi
kill -TERM "$bootpid"
rc=0
wait "$bootpid" || rc=$?
trap - EXIT
test "$rc" = 0 || test "$rc" = 143
node -e "$5"
test -s "$p/config" && test -s "$p/database.sqlite"
rm -f -- "$p/bootstrap.log"
cat > "$p/input.json"
n8n import:credentials --input="$p/input.json"
echo PASS_CREDENTIAL_IMPORT
n8n import:workflow --input=/fixtures/workflow.json
echo PASS_WORKFLOW_IMPORT
n8n export:credentials --all --output="$p/encrypted.json"
n8n export:workflow --all --output="$p/workflow-export.json"
node -e "$2" "$3"
rm -f -- "$p/input.json" "$p/encrypted.json" "$p/workflow-export.json"
test ! -e "$p/input.json"
echo PASS_NO_PLAINTEXT_FIXTURE_FILE
echo PASS_EXECUTE_START
n8n execute --id="$3" 2>&1'''
CREDENTIAL_ID = "careeropsReviewCI"
CREDENTIAL_NAME = "Synthetic review CI"
HOST = "careerops-review.internal"
PIN = "docker.n8n.io/n8nio/n8n:3.7.1@sha256:79fc8a8535736dcfec4435737a6ff263282f2ebae19cd9cf53505fff2dd439f6"

INACTIVE_EXPORT_JS = r'''function inactiveExport(wf){
 if(wf.active!==undefined&&wf.active!==false)return false;
 if(wf.activeVersionId!==undefined&&wf.activeVersionId!==null)return false;
 return wf.active===false||wf.activeVersionId===null;
}
'''

VERIFY_JS = INACTIVE_EXPORT_JS + r'''const fs=require("node:fs"), p="/home/node/.n8n/";
const input=JSON.parse(fs.readFileSync(p+"input.json","utf8"));
const raw=fs.readFileSync(p+"encrypted.json","utf8"), exp=JSON.parse(raw);
const val=input[0].data.value;
if(!Array.isArray(exp)||exp.length!==1||exp[0].id!=="careeropsReviewCI"||exp[0].type!=="httpHeaderAuth"||typeof exp[0].data!=="string"||!exp[0].data.length||raw.includes(val)||raw.includes(val.slice(7)))process.exit(94);
const workflowRaw=fs.readFileSync(p+"workflow-export.json","utf8"),wf=JSON.parse(workflowRaw);
if(!Array.isArray(wf)||wf.length!==1||wf[0].id!==process.argv[1]||!inactiveExport(wf[0])||workflowRaw.includes(val)||workflowRaw.includes(val.slice(7)))process.exit(94);
const req=wf[0].nodes.filter(x=>x.type==="n8n-nodes-base.httpRequest");
const allowed=new Set(["n8n-nodes-base.manualTrigger","n8n-nodes-base.httpRequest","n8n-nodes-base.if","n8n-nodes-base.set","n8n-nodes-base.stopAndError"]);
const fixture=JSON.parse(fs.readFileSync("/fixtures/workflow.json","utf8"));
if(req.length!==1||req[0].credentials.httpHeaderAuth.id!=="careeropsReviewCI"||req[0].parameters.sendHeaders===true||req[0].parameters.sendBody===true||req[0].parameters.options.allowUnauthorizedCerts===true||req[0].parameters.options.redirect.redirect.followRedirects!==false||req[0].parameters.url!==fixture.nodes[1].parameters.url||req[0].parameters.method!=="POST"||wf[0].nodes.length!==5||wf[0].nodes.some(n=>!allowed.has(n.type)))process.exit(94);
console.log("PASS_ENCRYPTED_INACTIVE_NO_INLINE_TOKEN");'''


def workflow(case, status, expected, host):
    if not re.fullmatch(r"[a-z]+", case) or host not in (HOST, "wrong.internal"):
        raise ValueError("Invalid fixture identity")
    def node(name, kind, version, x, y, parameters):
        return {"id": str(uuid5(NAMESPACE_URL, "careerops-review-ci/" + name)), "name": name,
                "type": "n8n-nodes-base." + kind, "typeVersion": version,
                "position": [x, y], "parameters": parameters}
    read = node("Review HTTPS", "httpRequest", 4.2, 240, 0, {
        "method": "POST", "url": f"https://{host}:8444/v1/review-batch",
        "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
        "options": {"timeout": 15000, "redirect": {"redirect": {"followRedirects": False}},
                    "response": {"response": {"fullResponse": True, "neverError": True,
                                              "responseFormat": "json"}}}})
    read["credentials"] = {"httpHeaderAuth": {"id": CREDENTIAL_ID, "name": CREDENTIAL_NAME}}
    # Negative TLS cases cannot reach this IF at all; the positive HTTP cases
    # must match both the actual status and all response-body fields exactly.
    checks = [f"$json.statusCode === {status}", "$json.body !== null", 'typeof $json.body === "object"',
              f"Object.keys($json.body).length === {len(expected)}"]
    checks += [f"$json.body.{key} === {json.dumps(value)}" for key, value in expected.items()]
    exact = "={{ " + " && ".join(checks) + " }}"
    nodes = [node("Manual fixture", "manualTrigger", 1, 0, 0, {}), read,
             node("Exact response", "if", 2.2, 480, 0, {"conditions": {
                 "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                 "conditions": [{"id": "exact-review-response", "leftValue": exact, "rightValue": "",
                                 "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                 "combinator": "and"}, "options": {}}),
             node("Expected result", "set", 3.4, 720, -100, {"mode": "raw",
                 "jsonOutput": '{"proof":"CAREEROPS_N8N_RESPONSE_EXACT"}', "options": {}}),
             node("Unexpected result", "stopAndError", 1, 720, 100, {"errorMessage": "CAREEROPS_N8N_RESPONSE_INVALID"})]
    def edge(name):
        return {"node": name, "type": "main", "index": 0}
    return {"id": "careeropsreview" + case, "name": "CI only — " + case, "active": False,
            "nodes": nodes, "connections": {"Manual fixture": {"main": [[edge("Review HTTPS")]]},
                "Review HTTPS": {"main": [[edge("Exact response")]]},
                "Exact response": {"main": [[edge("Expected result")], [edge("Unexpected result")]]}},
            "settings": {"executionOrder": "v1", "saveDataErrorExecution": "none",
                         "saveDataSuccessExecution": "none", "saveManualExecutions": False}}


ENV = {"N8N_LISTEN_ADDRESS": "127.0.0.1", "N8N_HOST": "localhost", "N8N_PORT": "5678",
       "N8N_RUNNERS_BROKER_LISTEN_ADDRESS": "127.0.0.1", "N8N_INSTANCE_OWNER_MANAGED_BY_ENV": "true",
       "N8N_INSTANCE_OWNER_EMAIL": "rehearsal@example.invalid", "N8N_INSTANCE_OWNER_FIRST_NAME": "Rehearsal",
       "N8N_INSTANCE_OWNER_LAST_NAME": "Temporary",
       "N8N_DIAGNOSTICS_ENABLED": "false", "N8N_VERSION_NOTIFICATIONS_ENABLED": "false",
       "N8N_TEMPLATES_ENABLED": "false", "N8N_COMMUNITY_PACKAGES_ENABLED": "false",
       "N8N_BLOCK_ENV_ACCESS_IN_NODE": "true", "N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES": "true",
       "N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS": "true",
       "NODES_EXCLUDE": '["n8n-nodes-base.executeCommand","n8n-nodes-base.localFileTrigger","n8n-nodes-base.readWriteFile","n8n-nodes-base.code"]',
       "EXECUTIONS_DATA_SAVE_ON_ERROR": "none", "EXECUTIONS_DATA_SAVE_ON_SUCCESS": "none",
       "EXECUTIONS_DATA_SAVE_MANUAL_EXECUTIONS": "false"}
MARKERS = ("PASS_ISOLATED_UID_ROUTE", "PASS_BOOTSTRAP_READY_LOOPBACK", "PASS_BOOTSTRAP_STOPPED_BEFORE_SECRET",
           "PASS_CREDENTIAL_IMPORT", "PASS_WORKFLOW_IMPORT", "PASS_ENCRYPTED_INACTIVE_NO_INLINE_TOKEN",
           "PASS_NO_PLAINTEXT_FIXTURE_FILE", "PASS_EXECUTE_START")
TLS_ERRORS = {"wronghost": r"ERR_TLS_CERT_ALTNAME_INVALID|hostname[^\n]{0,80}(?:does not|not match)|certificate[^\n]{0,80}(?:altname|altnames)",
              "untrusted": r"UNABLE_TO_VERIFY_LEAF_SIGNATURE|SELF_SIGNED_CERT_IN_CHAIN|DEPTH_ZERO_SELF_SIGNED_CERT|UNABLE_TO_GET_ISSUER_CERT_LOCALLY|unable to verify (?:the first|leaf) certificate|self.signed certificate|unable to get local issuer certificate"}


def pull_category(result):
    """Classify registry failure without emitting remote or process output."""
    message = (result.stdout + result.stderr).lower()
    # A mixed error must never make an integrity/auth/manifest refusal retryable.
    patterns = (
        ("integrity", r"digest mismatch|verification failed|checksum|certificate|x509"),
        ("authentication", r"unauthorized|authentication required|denied|\b401\b|\b403\b"),
        ("manifest", r"manifest unknown|manifest not found|no matching manifest|not found|\b404\b"),
        ("rate-limit", r"toomanyrequests|too many requests|rate.limit|\b429\b"),
        ("temporary-registry", r"\b50[0234]\b|service unavailable|bad gateway|unexpected eof|internal server error"),
        ("network", r"timeout|timed out|connection reset|connection refused|temporary failure|no such host|network is unreachable"),
    )
    return next((name for name, pattern in patterns if re.search(pattern, message)), "unclassified")


def acquire_pinned(docker, require, pause=sleep):
    # Never substitute a registry/tag/digest. Three bounded attempts, with
    # no retry for authentication, manifest or cryptographic failures.
    for attempt in range(3):
        result = docker("pull pinned n8n before isolated execution", "pull", PIN, timeout=180, check=False)
        if result.returncode == 0:
            break
        category = pull_category(result)
        print(f"Pinned n8n pull attempt {attempt + 1}: {category}, exit {result.returncode}", flush=True)
        require(category not in {"authentication", "manifest", "integrity"} and attempt < 2,
                "Pinned n8n acquisition failed: " + category)
        pause((15, 45)[attempt])
    identity = docker("inspect pinned n8n", "image", "inspect", "--format", "{{.Id}}", PIN).stdout.strip()
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", identity), "Invalid pinned n8n identity")
    return identity


def image_prepare(docker, require):
    # Match the repo pin, not a mutable tag or an unrelated installed image.
    pins = [line.strip().split()[1] for line in Path("compose.yaml").read_text().splitlines()
            if line.strip().startswith("image: docker.n8n.io/n8nio/n8n:")]
    require(pins == [PIN], "Unexpected n8n image pin")
    return acquire_pinned(docker, require)


def owner_bootstrap_hash(require):
    """Use distro bcrypt to generate a one-use hash; plaintext never leaves its process."""
    code = "import bcrypt, secrets; print(bcrypt.hashpw(secrets.token_bytes(32), bcrypt.gensalt(rounds=12)).decode('ascii'))"
    try:
        result = subprocess.run(["/usr/bin/python3", "-I", "-c", code], capture_output=True,
                                text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Synthetic owner hash generator unavailable") from None
    hashed = result.stdout.strip()
    require(result.returncode == 0 and re.fullmatch(r"\$2b\$12\$[./A-Za-z0-9]{53}", hashed),
            "Synthetic owner hash generation failed")
    return hashed


def qualify(docker, require, case, root, app_network, review_ip, ca, token, status, expected, image_id):
    host = "wrong.internal" if case == "wronghost" else HOST
    auth = secrets.token_urlsafe(32) if case == "wrongtoken" else token
    fixture = workflow(case, status, expected, host)
    wf_path = root / ("n8n-" + case + ".json")
    wf_path.write_text(json.dumps(fixture), encoding="utf-8")
    wf_path.chmod(0o444)
    require(token not in wf_path.read_text() and auth not in wf_path.read_text(), "Inline credential")
    credential = [{"id": CREDENTIAL_ID, "name": CREDENTIAL_NAME, "type": "httpHeaderAuth",
                   "data": {"name": "Authorization", "value": "Bearer " + auth}}]
    name = "careerops-review-ci-n8n-" + case
    require(docker("n8n container preflight", "container", "inspect", name, check=False).returncode != 0,
            "Existing n8n fixture")
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", image_id) and docker("exact n8n ID", "image", "inspect",
            "--format", "{{.Id}}", PIN).stdout.strip() == image_id, "n8n fixture image changed")
    net_before = json.loads(docker("n8n app network preflight", "network", "inspect", app_network).stdout)[0]
    require(net_before["Internal"] and len(net_before.get("Containers", {})) == 1, "Unexpected app endpoint")
    args = ["run", "--rm", "--pull", "never", "--name", name, "--label", "careerops.review-ci=synthetic-n8n",
            "--network", app_network, "--add-host", f"{host}:{review_ip}", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--log-driver", "none", "--memory", "1024m",
            "--pids-limit", "256", "--ulimit", "core=0:0", "--user", "1000:1000", "--read-only",
            "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,uid=1000,gid=1000,mode=0700",
            "--tmpfs", "/home/node/.n8n:rw,nosuid,nodev,noexec,uid=1000,gid=1000,mode=0700",
            "--tmpfs", "/home/node/.cache:rw,nosuid,nodev,noexec,uid=1000,gid=1000,mode=0700",
            "-i", "--mount", f"type=bind,source={wf_path},target=/fixtures/workflow.json,readonly"]
    if case != "untrusted":
        args += ["-e", "NODE_EXTRA_CA_CERTS=/fixtures/review-ca.crt", "--mount",
                 f"type=bind,source={ca},target=/fixtures/review-ca.crt,readonly"]
    env = dict(ENV)
    env["N8N_INSTANCE_OWNER_PASSWORD_HASH"] = owner_bootstrap_hash(require)
    for key, value in env.items():
        args += ["-e", key + "=" + value]
    try:
        result = docker("execute n8n native credential fixture", *args, "--entrypoint", "sh", PIN,
                        "-ec", SHELL, "sh", ROUTE_JS, VERIFY_JS, fixture["id"], BOOT_READY_JS, BOOT_STOP_JS,
                        data=json.dumps(credential), check=False, timeout=180)
    finally:
        residual = docker("n8n fixture residual", "container", "inspect", name, check=False)
        if residual.returncode == 0:
            info = json.loads(residual.stdout)[0]
            require(info["Config"]["Labels"].get("careerops.review-ci") == "synthetic-n8n", "Unexpected container owner")
            docker("remove residual fixture", "rm", "-f", info["Id"])
        wf_path.unlink()
        net_after = json.loads(docker("n8n peer cleanup", "network", "inspect", app_network).stdout)[0]
        require(net_after.get("Containers") == net_before.get("Containers"), "Unexpected app endpoint after fixture")
    found = [line for line in result.stdout.splitlines() if line in MARKERS]
    print(f"n8n fixture {case}: rc={result.returncode}, stages={','.join(found)}", flush=True)
    verify_execution(require, case, result)
    print("PASS: native n8n encrypted credential, inactive workflow, exact review " + case, flush=True)


def verify_execution(require, case, result):
    found = [line for line in result.stdout.splitlines() if line in MARKERS]
    require(found == list(MARKERS), "n8n fixture did not finish credential import")
    execution = result.stdout.split("PASS_EXECUTE_START\n", 1)[-1]
    if case in TLS_ERRORS:
        require(result.returncode != 0 and re.search(TLS_ERRORS[case], execution, re.I)
                and "CAREEROPS_N8N_RESPONSE_EXACT" not in execution
                and "CAREEROPS_N8N_RESPONSE_INVALID" not in execution, "TLS refusal not proven")
    else:
        require(result.returncode == 0 and re.search(r'"proof"\s*:\s*"CAREEROPS_N8N_RESPONSE_EXACT"', execution)
                and "CAREEROPS_N8N_RESPONSE_INVALID" not in execution, "Exact n8n response not proven")
