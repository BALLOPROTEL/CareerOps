"""Require a nonempty Alpine package inventory in the supplemental Trivy report."""
import json
import sys
from pathlib import Path


def main():
    report = json.loads(Path(sys.argv[1]).read_text())
    rows = [r for r in report.get("Results", []) if r.get("Class") == "os-pkgs" and r.get("Type") == "alpine"]
    if not rows or not any(r.get("Packages") for r in rows):
        raise SystemExit("OS coverage not established; obtain a trusted image SBOM and qualify its OS packages before deployment")
    count = sum(len(r.get("Packages") or []) for r in rows)
    print(f"PASS: Alpine OS inventory detected ({count} package records)")
    findings = [(r.get("Target"), v) for r in report.get("Results", []) for v in (r.get("Vulnerabilities") or []) if v.get("Severity") in {"HIGH", "CRITICAL"}]
    for target, v in findings:
        print(target, v.get("PkgName"), v.get("VulnerabilityID"), v.get("Severity"), v.get("InstalledVersion"), v.get("FixedVersion"))
    if findings:
        raise SystemExit(f"Supplemental scan blocked: {len(findings)} HIGH/CRITICAL findings")
    print("PASS: supplemental scan found zero HIGH/CRITICAL")


if __name__ == "__main__":
    main()
