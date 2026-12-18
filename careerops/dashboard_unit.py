"""Render only the fixed, fail-closed systemd unit for the private dashboard."""
import argparse
from ipaddress import ip_address

from careerops.dashboard_service import private_ipv4


def render_unit(address):
    ip = ip_address(address)
    if not private_ipv4(ip):
        raise ValueError("Private PostgreSQL IPv4 required")
    # Only a normalized IPv4 address is interpolated, not shell or paths.
    return f"""[Unit]
Description=CareerOps private read-only operator dashboard
After=docker.service network-online.target
ConditionPathExists=/etc/careerops/dashboard/activation-approved
ConditionPathExists=/etc/careerops/dashboard/postgres-password
ConditionPathExists=/etc/careerops/dashboard/operator-password
ConditionPathExists=/etc/careerops/dashboard/postgres-ca.pem
StartLimitIntervalSec=120
StartLimitBurst=5

[Service]
Type=simple
User=careerops-dashboard
Group=careerops-dashboard
WorkingDirectory=/opt/careerops-dashboard
Environment=PYTHONPATH=/opt/careerops-dashboard
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 -P -s -m careerops.dashboard_service --db-address {ip}
LoadCredential=postgres-password:/etc/careerops/dashboard/postgres-password
LoadCredential=operator-password:/etc/careerops/dashboard/operator-password
LoadCredential=postgres-ca.pem:/etc/careerops/dashboard/postgres-ca.pem
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
SystemCallArchitectures=native
RestrictAddressFamilies=AF_UNIX AF_INET
IPAddressDeny=any
IPAddressAllow=localhost
IPAddressAllow={ip}/32
Restart=on-failure
RestartSec=15s
TimeoutStopSec=15s

[Install]
WantedBy=multi-user.target
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-address", required=True)
    args = parser.parse_args()
    print(render_unit(args.db_address), end="")


if __name__ == "__main__":
    main()
