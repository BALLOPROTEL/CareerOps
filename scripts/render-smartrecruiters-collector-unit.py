"""Dedicated fixed SmartRecruiters public worker, no applicant data or remote submission."""
import argparse
from ipaddress import ip_address

def render(ipv4,collector_uid):
    ip=ip_address(ipv4)
    if ip.version!=4 or not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise ValueError("Public IPv4 required")
    if type(collector_uid) is not int or not 1000<=collector_uid<=60000 or collector_uid==10002:
        raise ValueError("Separate collector UID required")
    return f"""[Unit]
Description=CareerOps public-only approved SmartRecruiters collector
After=network-online.target careerops-dashboard.service
ConditionPathExists=/var/lib/careerops-review/requests/refresh.json

[Service]
Type=oneshot
User={collector_uid}
Group=10002
WorkingDirectory=/opt/careerops-review
ExecStart=/usr/bin/python3 -I -B -c "import sys; sys.path.insert(0,'/opt/careerops-review'); from careerops.smartrecruiters_worker import main; main()" --public-ip {ip}
UMask=0027
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/var/lib/careerops-review/feeds
InaccessiblePaths=-/var/lib/careerops-review/vault -/var/lib/careerops-review/runtime -/var/lib/careerops-review/business.age -/var/lib/careerops-review/business-identity.key -/var/lib/careerops-review/archive-identity.key -/var/lib/careerops-review/operator-password -/run/careerops-review -/etc/careerops-review -/etc/careerops -/run/docker.sock -/var/run/docker.sock
RestrictAddressFamilies=AF_INET
IPAddressDeny=any
IPAddressAllow={ip}/32
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes
TimeoutStartSec=340s
MemoryMax=192M
TasksMax=16
"""

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-ip",required=True)
    parser.add_argument("--collector-uid",required=True,type=int)
    args=parser.parse_args()
    print(render(args.public_ip,args.collector_uid),end="")
if __name__=="__main__":main()
