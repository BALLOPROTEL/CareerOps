"""Bounded load probe for two exact CI-only HTTPS peers; no live data or writes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from dataclasses import dataclass
import http.client
import json
from pathlib import Path
import re
import ssl
import sys
from threading import Barrier
from time import monotonic, sleep

BRIDGE = "careerops-n8n-bridge.internal"
REVIEW = "careerops-review.internal"
WORKERS = 4
WAVES = 3
CLOSE_ERRORS = (ConnectionResetError, BrokenPipeError, ssl.SSLEOFError)
BUSY = {"error": "review_busy"}
STAGE = "dispatch"


def stage(name):
    global STAGE
    STAGE = name


def check(ok):
    if not ok:
        raise ValueError("Unexpected private load result")


def same(left, right):
    # JSON comparison distinguishes booleans from integers.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int
    path: str
    method: str
    ca: str

    def connection(self):
        context = ssl.create_default_context(cafile=self.ca)
        client = http.client.HTTPSConnection(self.host, self.port, timeout=5, context=context)
        try:
            client.connect()
        except BaseException:
            client.close()
            raise
        return client


def response(client, endpoint, credential):
    client.request(endpoint.method, endpoint.path, headers={"Authorization": "Bearer " + credential})
    with client.getresponse() as r:
        length = r.getheader("Content-Length")
        check(r.getheader("Cache-Control") == "no-store" and r.getheader("Content-Type") == "application/json"
              and r.getheader("Transfer-Encoding") is None and r.getheader("Connection") == "close"
              and length is not None and re.fullmatch(r"[0-9]{1,4}", length))
        size = int(length)
        check(0 < size <= 1024 and r.fp is not None)
        # HTTPResponse.read() stops at Content-Length, hiding surplus bytes.
        # Its buffered wire stream is positioned just after the headers.
        # Because Connection: close is required, a blocking bounded read must
        # reach EOF to return exactly size bytes. Extra data or timeout fails.
        raw = r.fp.read(size + 1)
        check(len(raw) == size)
        return r.status, json.loads(raw)


def exact(result, code, body):
    check(type(result[0]) is int and result[0] == code and same(result[1], body))


def overflow(endpoint):
    # A fifth verified TLS handshake must not succeed. Only a transport close
    # after beginning the handshake is acceptable; never a cert error/timeout.
    try:
        client = endpoint.connection()
    except CLOSE_ERRORS:
        return
    client.close()
    raise ValueError("Unbounded TLS workers")


def open_after_release(endpoint):
    # Retry only a specific transport closure while workers release; after
    # TLS establishment no retry of an unexpected HTTP result is allowed.
    for _ in range(10):
        try:
            return endpoint.connection()
        except CLOSE_ERRORS:
            sleep(0.1)
    raise ValueError("TLS worker recovery not proven")


def recover(endpoint, token, code, body):
    with closing(open_after_release(endpoint)) as client:
        exact(response(client, endpoint, token), code, body)


def saturation(endpoint, other, token, other_token, expected, other_expected):
    for _ in range(2):
        with ExitStack() as stack:
            # Four complete, certificate-verified handshakes keep four workers
            # occupied awaiting the request. No partial HTTP, body, or token.
            for _ in range(WORKERS):
                stack.enter_context(closing(open_after_release(endpoint)))
            overflow(endpoint)
            with closing(open_after_release(other)) as client:
                exact(response(client, other, other_token), *other_expected)
            overflow(endpoint)
        recover(endpoint, token, *expected)
    return 4  # two overflow attempts per cycle; two complete recovery cycles


def contention(endpoint, token, expected):
    counts = {200: 0, 429: 0}
    elapsed = 0
    for _ in range(WAVES):
        with ExitStack() as stack:
            clients = [stack.enter_context(closing(open_after_release(endpoint))) for _ in range(WORKERS)]
            barrier = Barrier(WORKERS)
            def post(client):
                barrier.wait(timeout=3)
                start = monotonic()
                result = response(client, endpoint, token)
                return result, round((monotonic() - start) * 1000)
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                results = list(pool.map(post, clients))
        prior = counts[200]
        for result, ms in results:
            if result[0] == 200:
                exact(result, 200, expected)
            else:
                exact(result, 429, BUSY)
            counts[result[0]] += 1
            elapsed = max(elapsed, ms)
        check(counts[200] > prior)
        recover(endpoint, token, 200, expected)
        if counts[429]:
            break
    check(counts[200] >= 1 and counts[429] >= 1)
    return counts[200], counts[429], elapsed


def validate_proof(require, proof):
    fields = {"status_overflow", "review_overflow", "review_success", "review_busy", "review_max_ms"}
    require(type(proof) is dict and set(proof) == fields
            and all(type(value) is int for value in proof.values()), "Malformed load proof")
    require(proof["status_overflow"] == proof["review_overflow"] == 4
            and proof["review_success"] >= 1 and proof["review_busy"] >= 1
            and proof["review_success"] + proof["review_busy"] in (4, 8, 12)
            and 0 <= proof["review_max_ms"] <= 10000, "Incomplete load proof")


def qualify_load(docker, require, controls, status, fingerprint, limits, app_network,
                 topology, peer_ids, bridge_ca, review_ca, bridge_token, review_token, image):
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", image)
            and docker("exact load image", "image", "inspect", "--format", "{{.Id}}", image).stdout.strip() == image,
            "Unexpected load peer image")
    controls(False, 2)
    try:
        before = fingerprint()
        snapshot = status()
        require(snapshot["mode"] == "simulation" and snapshot["emergency_stop"] is False
                and snapshot["daily_limit"] == 2 and snapshot["simulated_today"] == 1
                and snapshot["applications_sent"] == 0, "Invalid synthetic load state")
        net = json.loads(docker("load peer preflight", "network", "inspect", app_network).stdout)[0]
        require(net["Internal"] and set(net.get("Containers") or {}) == peer_ids, "Unexpected load peers")
        config = {"bridge_token": bridge_token, "review_token": review_token, "status": snapshot}
        name = "careerops-joint-ci-load"
        require(docker("load container preflight", "container", "inspect", name, check=False).returncode != 0,
                "Existing load fixture")
        try:
            result = docker("joint bounded load", "run", "--rm", *limits, "--log-driver", "none", "--name", name,
                            "--label", "careerops.review-ci=synthetic-load",
                            "--network", app_network, "--add-host", f"{BRIDGE}:{topology.bridge_app}",
                            "--add-host", f"{REVIEW}:{topology.review_app}",
                            "--mount", f"type=bind,source={bridge_ca},target=/fixture/bridge-ca.pem,readonly",
                            "--mount", f"type=bind,source={review_ca},target=/fixture/review-ca.pem,readonly",
                            "--entrypoint", "/usr/bin/python3", "-i", image, "-I", "-B", "-c",
                            Path(__file__).read_text(), data=json.dumps(config), check=False, timeout=120)
            if result.returncode:
                markers = [line for line in result.stdout.splitlines()
                           if re.fullmatch(r"REFUS_LOAD:[a-z-]+:[A-Za-z]+", line)]
                require(False, "Bounded load: " + (markers[0] if len(markers) == 1 else "no proof"))
            lines = result.stdout.splitlines()
            require(len(lines) == 1 and lines[0].startswith("PASS_LOAD:"), "Missing bounded load proof")
            proof = json.loads(lines[0][len("PASS_LOAD:"):])
            validate_proof(require, proof)
        finally:
            residual = docker("load residual", "container", "inspect", name, check=False)
            if residual.returncode == 0:
                info = json.loads(residual.stdout)[0]
                require(info["Config"]["Labels"].get("careerops.review-ci") == "synthetic-load",
                        "Unexpected load container owner")
                docker("remove load residual", "rm", "-f", info["Id"])
            after = json.loads(docker("load peer cleanup", "network", "inspect", app_network).stdout)[0]
            require(after.get("Containers") == net.get("Containers"), "Unexpected residual load peer")
        require(before == fingerprint() and same(status(), snapshot), "Load probe changed business state")
        print("PASS: bounded load, independent peers, recovery, " + json.dumps(proof, sort_keys=True), flush=True)
    finally:
        controls(True, 1)
    restored = status()
    require(restored["mode"] == "simulation" and restored["emergency_stop"] is True
            and restored["daily_limit"] == 1 and restored["simulated_today"] == 1
            and restored["applications_sent"] == 0, "Load controls not restored")


def main():
    sys.path.insert(0, "/opt/careerops")
    from careerops.review_runtime import runtime_guard, _token
    stage("guard")
    runtime_guard()
    config = json.load(sys.stdin)
    check(type(config) is dict and set(config) == {"bridge_token", "review_token", "status"})
    bridge_token = _token(config["bridge_token"].encode("ascii"))
    review_token = _token(config["review_token"].encode("ascii"))
    check(bridge_token != review_token)
    status = config["status"]
    check(type(status) is dict and set(status) == {"mode", "quota_day", "emergency_stop", "daily_limit",
                                                 "simulated_today", "applications_sent"})
    check(same({key: status[key] for key in status if key != "quota_day"},
               {"mode": "simulation", "emergency_stop": False, "daily_limit": 2,
                "simulated_today": 1, "applications_sent": 0}))
    expected = {"result": "REVIEW_ONLY", "offers": 4, "drafts": 1, "review": 1,
                "duplicate": 1, "deferred": 1, "reservations_created": 0, "applications_sent": 0}
    bridge = Endpoint(BRIDGE, 8443, "/v1/simulation-status", "GET", "/fixture/bridge-ca.pem")
    review = Endpoint(REVIEW, 8444, "/v1/review-batch", "POST", "/fixture/review-ca.pem")
    stage("bridge-saturation")
    status_overflow = saturation(bridge, review, bridge_token, review_token, (200, status), (200, expected))
    stage("review-saturation")
    review_overflow = saturation(review, bridge, review_token, bridge_token, (200, expected), (200, status))
    stage("review-contention")
    success, busy, elapsed = contention(review, review_token, expected)
    print("PASS_LOAD:" + json.dumps(dict(status_overflow=status_overflow, review_overflow=review_overflow,
          review_success=success, review_busy=busy, review_max_ms=elapsed)), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("REFUS_LOAD:" + STAGE + ":" + type(exc).__name__, flush=True)
        raise SystemExit(1) from None
