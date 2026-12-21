"""CI-only fixed HTTPS status client; no raw request or response is logged."""
import http.client,json,os,ssl,sys
from pathlib import Path
sys.path.insert(0,"/opt/careerops")
from careerops.n8n_status_bridge_service import no_default_route
def require(ok):
    if not ok: raise ValueError("Invalid status proof")
def main():
    ipv6=Path("/proc/net/ipv6_route")
    require(os.geteuid()==10001 and os.getegid()==10001 and os.statvfs("/").f_flag & os.ST_RDONLY)
    flags=dict(line.split(":",1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    require(flags.get("NoNewPrivs","").strip()=="1" and int(flags["CapEff"].strip(),16)==0)
    require(no_default_route(Path("/proc/net/route").read_text(),ipv6.read_text() if ipv6.is_file() else ""))
    request=json.load(sys.stdin)
    require(set(request)=={"token","status","body"})
    context=ssl.create_default_context(cafile="/fixture/ca.crt")
    c=http.client.HTTPSConnection("careerops-n8n-bridge.internal",8443,context=context,timeout=10)
    try:
        try: c.connect()
        except ssl.SSLCertVerificationError:
            require(request["status"] is None)
            return
        require(request["status"] is not None)
        c.request("GET","/v1/simulation-status",headers={"Authorization":"Bearer "+request["token"]})
        r=c.getresponse()
        require(r.status==request["status"] and r.getheader("Cache-Control")=="no-store" and
                r.getheader("Content-Type")=="application/json" and r.getheader("Transfer-Encoding") is None)
        raw=r.read(4097)
        require(len(raw)<=4096 and r.getheader("Content-Length")==str(len(raw)))
        def unique(pairs):
            value={}
            for k,v in pairs:
                require(k not in value)
                value[k]=v
            return value
        require(json.dumps(json.loads(raw,object_pairs_hook=unique),sort_keys=True)==json.dumps(request["body"],sort_keys=True))
    finally: c.close()
if __name__ == "__main__":
    try:
        main()
        print("PASS_STATUS_PEER")
    except Exception:
        sys.exit(1)

