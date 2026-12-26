"""Disposable CI proof of systemd service rehydration and private SSH relay.
All identities, sources and documents are fixtures. Never invoke on VPS.
"""
import os
import re
import secrets
import subprocess
import time
from pathlib import Path


def qualify_service(seed,pg_image,review_image,feed,source):
    if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_OS')!='Linux':
        raise PermissionError('Synthetic GitHub CI only')
    base=Path('/opt/careerops-review');config=Path('/etc/careerops-review');state=Path('/var/lib/careerops-review');runtime=Path('/run/careerops-review')
    unit=Path('/etc/systemd/system/careerops-review-zone.service')
    service='careerops-review-zone.service'
    def run(label,*args,ok=True,timeout=120):
        result=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
        if ok and result.returncode:raise RuntimeError(f'{label}: exit {result.returncode}')
        return result
    def root(label,*args,**kwargs):return run(label,'sudo',*map(str,args),**kwargs)
    def install(src,dst,mode='400',owner='0',group='0'):
        root('install synthetic member','install','-m',mode,'-o',owner,'-g',group,src,dst)
    for path in (base,config,state,runtime,unit):
        if root('path preflight','test','-e',path,ok=False).returncode==0 or root('symlink preflight','test','-L',path,ok=False).returncode==0:raise RuntimeError('Existing fixture destination')
    for ident in ('careerops','10004'):
        if run('uid preflight','getent','passwd',ident,ok=False).returncode==0:raise RuntimeError('Existing fixture user')
    for name in ('careerops-review-zone-db','careerops-review-zone-web'):
        if run('container preflight','docker','container','inspect',name,ok=False).returncode==0:raise RuntimeError('Existing fixture service')
    password=seed.parent/'service-password'
    password.write_text(secrets.token_hex(32)+'\n');password.chmod(0o600)
    seed_identity=seed.parent/'seed-age-key'
    run('seed age key','age-keygen','-o',str(seed_identity))
    recipient=run('seed recipient','age-keygen','-y',str(seed_identity)).stdout.strip()
    encrypted=seed.parent/'seed.age'
    run('encrypt fixture seed','age','-r',recipient,'-o',str(encrypted),str(seed))
    archive_identity=seed.parent/'service-archive-key'
    run('archive age key','age-keygen','-o',str(archive_identity))
    added_user=False;created=False
    try:
        root('create fixture SSH operator','useradd','--system','--user-group','--no-create-home','--shell','/usr/sbin/nologin','careerops');added_user=True
        root('create zone directories','mkdir','-m','700',base,config,state);created=True
        root('create source directories','mkdir','-p',base/'scripts',base/'infra/review-portal')
        root('allow traversal of public code','chmod','755',base)
        root('create vault','install','-d','-m','700','-o','10002','-g','10002',state/'vault')
        root('create request directory','install','-d','-m','2750','-o','10002','-g','10002',state/'requests')
        root('create feed directory','install','-d','-m','2750','-o','10003','-g','10002',state/'feeds')
        root('restore setgid modes','chmod','2750',state/'requests',state/'feeds')
        root('allow only path traversal','chmod','711',state)
        install(source/'scripts/provision-review-reader.sql',base/'scripts/provision-review-reader.sql')
        install(source/'scripts/ci-portal-probe.py',base/'scripts/ci-portal-probe.py','644')
        for name,mode in (('run-zone.sh','755'),('private-relay.py','644')):
            install(source/'infra/review-portal'/name,base/'infra/review-portal'/name,mode)
        install(source/'infra/review-portal/careerops-review-zone.service',unit,'644')
        for name,value in (('pg-image-id',pg_image),('review-image-id',review_image),('origin','http://127.0.0.1:8766'),('ready','synthetic CI only')):
            path=seed.parent/name;path.write_text(value+'\n');install(path,config/name)
        for src,dst in ((encrypted,'business.age'),(seed_identity,'business-identity.key'),(archive_identity,'archive-identity.key'),(password,'operator-password')):install(src,state/dst)
        install(feed,state/'feeds/latest.json','640','10003','10002')
        root('reload CI systemd','systemctl','daemon-reload')
        def start():
            root('start service','systemctl','start',service)
            for i in range(90):
                if root('socket readiness','test','-S',runtime/'socket/portal.sock',ok=False).returncode==0:break
                if i>5 and root('service live','systemctl','is-active','--quiet',service,ok=False).returncode!=0:break
                time.sleep(1)
            else:raise RuntimeError('Service socket timeout')
            if root('socket readiness','test','-S',runtime/'socket/portal.sock',ok=False).returncode!=0:
                logs=root('synthetic stage markers','journalctl','-u',service,'-n','25','--no-pager','-o','cat',ok=False).stdout
                for line in logs.splitlines():
                    if re.fullmatch(r'(Refused at phase [a-z]+ line [0-9]+|CareerOps zone stopped/refused at [a-z]+)',line):print(line)
                raise RuntimeError('Permanent service startup refused')
            group=run('operator group','id','-g','careerops').stdout.strip()
            install(password,runtime/'socket/ci-password','400','careerops',group)
            root('operator can read socket','-u','careerops','test','-w',runtime/'socket/portal.sock')
            # No public TCP listener or host loopback listener was added by this service.
            result=run('host ports','ss','-ltnH').stdout
            if re.search(r':8766\s',result):raise RuntimeError('Unexpected host TCP dashboard')
        def probe(mode):
            return root('private operator browser '+mode,'-u','careerops','/usr/bin/python3','-I',base/'scripts/ci-portal-probe.py',runtime/'socket/ci-password',mode,runtime/'socket/portal.sock',timeout=120).stdout.strip()
        start();probe('approve');first=probe('generate')
        if not re.fullmatch('[a-f0-9]{64}',first):raise RuntimeError('Missing PDF proof')
        counts=run('zero business writes','docker','exec','careerops-review-zone-db','psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d','careerops','-c',"SELECT (SELECT count(*) FROM careerops.reservations)::text || ':' ||(SELECT count(*) FROM careerops.applications)::text || ':' ||(SELECT count(*) FROM careerops.simulation_ledger)::text;").stdout.strip()
        if counts!='0:0:0':raise RuntimeError('Business writes detected in permanent service')
        root('stop permanent zone','systemctl','stop',service)
        for name in ('careerops-review-zone-db','careerops-review-zone-web'):
            if run('disposable container cleanup','docker','container','inspect',name,ok=False).returncode==0:raise RuntimeError('Container remained after service stop')
        start();second=probe('reopen')
        if first!=second:raise RuntimeError('Vault did not persist across service restart')
        root('stop permanent zone','systemctl','stop',service)
        print('PASS: permanent systemd rehydration from encrypted synthetic business seed, private UNIX operator relay, 10 CVs retained after whole-service restart')
    finally:
        if created:
            root('stop only fixture service','systemctl','stop',service,ok=False)
            for name in ('careerops-review-zone-db','careerops-review-zone-web'):
                existing=run('fixture container labels','docker','inspect','--format','{{index .Config.Labels "careerops.zone"}}',name,ok=False)
                if existing.returncode==0 and existing.stdout.strip()=='isolated-review':run('remove only fixture container','docker','rm','-f',name,ok=False)
            root('delete fixture service','rm','-f',unit,ok=False)
            root('delete fixture paths','rm','-rf','--',base,config,state,runtime,ok=False)
            root('reload fixture systemd','systemctl','daemon-reload',ok=False)
        if added_user:root('remove synthetic operator','userdel','careerops',ok=False)
