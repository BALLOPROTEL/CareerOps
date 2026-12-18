import unittest

from careerops.dashboard_unit import render_unit


class DashboardUnitTests(unittest.TestCase):
    def test_fixed_privileged_boundaries_and_interlock(self):
        unit = render_unit("172.30.44.9")
        for line in (
            "User=careerops-dashboard", "Group=careerops-dashboard",
            "NoNewPrivileges=yes", "CapabilityBoundingSet=", "ProtectSystem=strict",
            "ProtectHome=yes", "PrivateDevices=yes", "UMask=0077",
            "IPAddressDeny=any", "IPAddressAllow=localhost",
            "IPAddressAllow=172.30.44.9/32",
            "ConditionPathExists=/etc/careerops/dashboard/activation-approved",
            "ConditionPathExists=/etc/careerops/dashboard/postgres-password",
            "ConditionPathExists=/etc/careerops/dashboard/operator-password",
            "ConditionPathExists=/etc/careerops/dashboard/postgres-ca.pem",
            "LoadCredential=postgres-password:/etc/careerops/dashboard/postgres-password",
            "LoadCredential=operator-password:/etc/careerops/dashboard/operator-password",
            "LoadCredential=postgres-ca.pem:/etc/careerops/dashboard/postgres-ca.pem",
            "ExecStart=/usr/bin/python3 -P -s -m careerops.dashboard_service --db-address 172.30.44.9",
        ):
            self.assertIn(line, unit.splitlines())
        self.assertNotIn("ExecStartPre=", unit)
        self.assertNotIn("Requires=docker.service", unit)
        self.assertNotIn("ReadWritePaths=", unit)
        self.assertNotIn("EnvironmentFile=", unit)
        self.assertEqual(unit.count("LoadCredential="), 3)

    def test_reject_public_and_injected_addresses(self):
        for addr in ("8.8.8.8", "127.0.0.1", "::1", "localhost",
                     "172.30.44.9/24", "172.30.44.9\nUser=root",
                     "172.30.44.9; sudo -i", "100.64.0.1"):
            with self.subTest(addr=addr), self.assertRaises(ValueError):
                render_unit(addr)
