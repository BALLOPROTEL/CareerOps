"""CI-only cross-source HBA denial probe; the synthetic credential enters on stdin."""
import sys
from pathlib import Path
import psycopg2
sys.path.insert(0,"/opt/careerops")
from careerops.dashboard_service import DB_HOST
from careerops.n8n_status_bridge import BRIDGE_ROLE
def main():
    if len(sys.argv) != 2:
        raise ValueError("Invalid fixture arguments")
    if sys.argv[1]=="fromreview":
        from careerops import review_runtime
        review_runtime.runtime_guard()
        directory=Path("/run/careerops-review/runtime")
        cfg=review_runtime.network_config(review_runtime.read_inputs()["network.json"])
        role=BRIDGE_ROLE
    elif sys.argv[1]=="frombridge":
        from careerops import n8n_status_bridge_service
        n8n_status_bridge_service.runtime_guard()
        directory=Path("/run/careerops-bridge")
        cfg=n8n_status_bridge_service.network_config(n8n_status_bridge_service.read_credential("network.json"))
        role="careerops_review_reader"
    else: raise ValueError("Invalid fixture")
    credential=sys.stdin.read()
    if not 32 <= len(credential) <= 128 or not credential.isascii() or not all(c.isalnum() or c in "-_" for c in credential):
        raise ValueError("Invalid synthetic credential")
    try:
        conn=psycopg2.connect(host=DB_HOST,hostaddr=cfg["database"],port=5432,dbname="careerops",
                              user=role,password=credential,sslmode="verify-full",
                              sslrootcert=str(directory/"postgres-ca.pem"),connect_timeout=5,gssencmode="disable")
    except psycopg2.OperationalError as exc:
        if "pg_hba.conf rejects connection" not in str(exc):
            raise ValueError("Expected HBA denial")
    else:
        conn.close()
        raise ValueError("Unexpected cross-source connection")
if __name__ == "__main__":
    try:
        main()
        print("PASS_CROSS_ROLE_HBA")
    except Exception:
        sys.exit(1)

