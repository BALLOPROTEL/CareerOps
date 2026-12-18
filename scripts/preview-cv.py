#!/usr/bin/env python3
"""Offline review only, on a private approved profile copy. Never sends or writes SQL."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from careerops.cv_document import load_document
from careerops.cv_pdf import render_cv
from careerops.cv_message import make_message

VARIANTS=(
    ("DevOps","Ingénieur DevOps junior",("DevOps","Linux","Docker","Kubernetes","CI/CD","GitHub Actions","OpenShift","AutoSys","Dynatrace","observabilité","automatisation","Jenkins","tests","DevSecOps")),
    ("Production","Ingénieur Production IT junior",("Production IT","Linux","AutoSys","batch","incidents","supervision","changements","déploiements","Dynatrace","scripting","observabilité","Prometheus","Grafana","sauvegarde","Linux")),
    ("Cloud","Ingénieur Cloud junior",("Cloud","Linux","Docker","Kubernetes","CI/CD","OpenShift","IaC","automatisation","microservices","architecture","infrastructure","PostgreSQL","sauvegarde")),
)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--sha256",required=True)
    parser.add_argument("--availability",required=True)
    parser.add_argument("--confirm-approved-copy",action="store_true",required=True,
                        help="Operator confirms exact file has already been approved in SQL")
    parser.add_argument("--limit",type=int,default=18,choices=range(12,19))
    args=parser.parse_args()
    if args.profile.is_symlink() or not args.profile.is_file() or args.profile.stat().st_mode & 0o077:
        raise SystemExit("Private regular profile file required")
    if args.profile.resolve().is_relative_to(ROOT) or args.output.resolve().is_relative_to(ROOT):
        raise SystemExit("Keep private data and artifacts outside repository")
    raw=args.profile.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=args.sha256:
        raise SystemExit("Profile digest mismatch")
    data=json.loads(raw)
    # This local copy cannot change database approval or emergency stop.
    data["approved"]=True
    profile=load_document(json.dumps(data,ensure_ascii=False))
    os.umask(0o077)
    args.output.mkdir(mode=0o700,parents=True,exist_ok=False)
    for i,(name,title,words) in enumerate(VARIANTS,1):
        selection=profile.select(words,limit=args.limit)
        pdf=render_cv(profile,selection,target_title=title,keywords=words,availability=args.availability,contract_types=("CDI",))
        msg=make_message(profile,selection,employer="Entreprise fictive",title=title,
                         reference=f"TEST-J04-V23-{i}",keywords=words,availability=args.availability)
        if not msg.requires_review or msg.applications_sent!=0:
            raise RuntimeError("Unexpected review state")
        (args.output/f"CV_{name}_RECETTE_V23.pdf").write_bytes(pdf)
        (args.output/f"Message_{name}_RECETTE_V23.txt").write_text(msg.subject+"\n\n"+msg.body,encoding="utf-8")
        print(f"PASS: {name}, {len(selection.facts)} faits, SHA256 {hashlib.sha256(pdf).hexdigest()}")
    print("PASS: review artifacts only, zero submissions")

if __name__=="__main__":
    main()
