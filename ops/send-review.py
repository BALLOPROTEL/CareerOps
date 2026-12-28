"""Never on PRs. Deployment credentials restricted to the dedicated environment."""
import ipaddress,json,os,re,subprocess,sys,tarfile,tempfile
from pathlib import Path
REPO='BALLOPROTEL/CareerOps'

def need(ok,why):
    if not ok:raise RuntimeError(why)

def get_artifact(artifact,p):
    need(type(artifact) is int and 0<artifact<10**13,'artifact id')
    with p.open('xb') as f:
        r=subprocess.run(['gh','api',f'repos/{REPO}/actions/artifacts/{artifact}/zip'],stdout=f,stderr=subprocess.DEVNULL,timeout=240)
    need(r.returncode==0 and 0<p.stat().st_size<=170*1024*1024,'artifact download failed')

def main():
    os.umask(0o077)
    need(os.environ.get('GITHUB_REPOSITORY')==REPO and os.environ.get('GITHUB_REF')=='refs/heads/ops/careerops-review-deploy' and os.environ.get('GITHUB_EVENT_NAME')=='push','untrusted workflow context')
    command=json.loads(Path('ops/review-command.json').read_text());action=command.get('action')
    need(action in ('status','deploy','upgrade') and re.fullmatch(r'[A-Za-z0-9_-]{8,80}',command.get('nonce','')),'invalid request')
    need(set(command)==({'action','nonce','run','artifact'} if action=='upgrade' else {'action','nonce'}),'invalid fields')
    key=os.environ.pop('REVIEW_KEY','');host=os.environ.pop('REVIEW_HOST','');port=os.environ.pop('REVIEW_PORT','');known=os.environ.pop('REVIEW_KNOWN_HOSTS','')
    need(key.startswith('-----BEGIN OPENSSH PRIVATE KEY-----') and 0<len(key)<8192,'deployment key not configured')
    need(ipaddress.ip_address(host).is_global and re.fullmatch(r'[0-9]{1,5}',port) and 1<=int(port)<=65535,'host or port invalid')
    need(re.fullmatch(r'(?:\[[0-9.]+\]:[0-9]+|[0-9.]+) ssh-ed25519 [A-Za-z0-9+/=]+\n?',known),'host pin unavailable')
    with tempfile.TemporaryDirectory(prefix='careerops-ssh-') as tmp:
        d=Path(tmp);(d/'key').write_text(key.rstrip()+'\n');(d/'key').chmod(0o600);(d/'known_hosts').write_text(known.rstrip()+'\n')
        command_line=['ssh','-F','/dev/null','-p',port,'-i',str(d/'key'),'-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','IdentityAgent=none','-o','StrictHostKeyChecking=yes','-o','GlobalKnownHostsFile=/dev/null','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-o','HostKeyAlgorithms=ssh-ed25519','-o','ClearAllForwardings=yes','-o','ConnectTimeout=20','-o','ServerAliveInterval=20','-o','ServerAliveCountMax=3','-T','careerops-deploy@'+host,action]
        if action=='status':
            p=subprocess.run(command_line,stdin=subprocess.DEVNULL,timeout=120)
        else:
            if action=='deploy':
                get_artifact(18057886424,d/'review.zip');get_artifact(18058431146,d/'postgres.zip');files=['review.zip','postgres.zip']
            else:
                need(type(command['run']) is int and type(command['artifact']) is int,'release ids');get_artifact(command['artifact'],d/'review.zip')
                (d/'release.json').write_text(json.dumps({'run':command['run'],'artifact':command['artifact']}));files=['review.zip','release.json']
            with tarfile.open(d/'bundle.tar','w') as archive:
                for name in files:archive.add(d/name,arcname=name,recursive=False)
            with (d/'bundle.tar').open('rb') as f:p=subprocess.run(command_line,stdin=f,timeout=720)
        need(p.returncode==0,'remote restricted operation failed')
        print('CAREEROPS_REMOTE_'+action.upper()+'=PASS')
if __name__=='__main__':
    try:main()
    except Exception as exc:print('REFUS: '+(str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__),file=sys.stderr);sys.exit(1)
