"""Synthetic CI browser client, called only inside the disposable namespace."""
from base64 import b64encode
from hashlib import sha256
import http.client
import argparse
import re
import socket
import sys
from urllib.parse import urlencode


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("ready","stopped","approve","generate","reopen"))
    parser.add_argument("--unix",action="store_true",help="Use fixed private fixture socket")
    args=parser.parse_args()
    password=sys.stdin.read(130).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}",password):
        raise ValueError("Invalid fixture credential")
    mode=args.mode
    origin="http://127.0.0.1:8766"
    auth="Basic "+b64encode(("operator:"+password).encode()).decode()
    def call(method,path,fields=None,*,authenticated=True,same_origin=True):
        if method not in ("GET","POST") or not re.fullmatch(r"/dashboard(?:/(?:offres|documents|statistiques|collecte|approuver|generer|valider|cv/[a-f0-9]{32}))?",path):
            raise ValueError("Fixed local fixture route required")
        class LocalHTTP(http.client.HTTPConnection):
            def connect(self):
                if args.unix:
                    self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
                    self.sock.settimeout(self.timeout)
                    self.sock.connect("/run/careerops-review/socket/portal.sock")
                else:super().connect()
        c=LocalHTTP("127.0.0.1",8766,timeout=60)
        headers={"Authorization":auth} if authenticated else {}
        body=None
        if fields is not None:
            body=urlencode(fields)
            headers.update({"Content-Type":"application/x-www-form-urlencoded","Origin":origin if same_origin else "https://example.invalid"})
        try:
            c.request(method,path,body,headers)
            r=c.getresponse()
            return r.status,dict(r.getheaders()),r.read()
        finally:c.close()
    assert call("GET","/dashboard",authenticated=False)[0]==401
    status,headers,_=call("GET","/dashboard")
    assert status==200 and headers.get("Referrer-Policy")=="same-origin"
    if mode=="ready":return
    page=call("GET","/dashboard/offres")[2].decode()
    lot=re.search('name="lot" value="([a-f0-9]{64})"',page)
    csrf=re.search('name="csrf" value="([^\"]+)"',page).group(1)
    if mode in ("stopped","approve"):
        assert lot
        fields=[("csrf",csrf),("lot",lot.group(1))]
        assert call("POST","/dashboard/approuver",fields,same_origin=False)[0]==403
        assert call("POST","/dashboard/collecte",[("csrf","wrong")])[0]==403
        assert call("POST","/dashboard/collecte",[("csrf",csrf)])[1]["Location"].endswith("notice=refresh")
        assert call("POST","/dashboard/approuver",fields)[1]["Location"].endswith("notice=approved")
        page=call("GET","/dashboard/offres")[2].decode()
        if mode=="stopped":assert 'name="offer"' not in page
        else:assert len(re.findall('name="offer" value="([a-f0-9]{64})"',page))==10
        return
    if mode=="generate":
        assert lot
        ids=re.findall('name="offer" value="([a-f0-9]{64})"',page)
        assert len(ids)==10
        fields=[("csrf",csrf),("lot",lot.group(1))]+[("offer",i) for i in ids]
        assert call("POST","/dashboard/generer",fields)[1]["Location"].endswith("notice=generated")
    elif mode!="reopen":raise ValueError("Invalid fixture mode")
    page=call("GET","/dashboard/documents")[2].decode()
    links=re.findall('href="(/dashboard/cv/[a-f0-9]{32})"',page)
    assert len(links)==10
    hashes=[]
    for link in links:
        status,headers,pdf=call("GET",link)
        assert status==200 and headers["Content-Type"]=="application/pdf" and pdf.startswith(b"%PDF-") and len(pdf)>1000
        hashes.append(sha256(pdf).hexdigest())
    assert len(set(hashes))==10
    if mode=="generate":
        assert call("POST","/dashboard/valider",[("csrf",csrf),("id",links[0].rsplit("/",1)[1])])[1]["Location"].endswith("notice=validated")
    assert call("GET","/dashboard/statistiques")[0]==200
    print(sha256("".join(sorted(hashes)).encode()).hexdigest())

if __name__=="__main__":main()
