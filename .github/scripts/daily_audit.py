"""Keep the audit exit status and classify only the known daily repeat."""
import json
import os
import subprocess
import sys

CVE = "CVE-2026-137940"
GHSA = "GHSA-rr9w-vmjp-9cg9"


def known_only(report):
    findings = []
    for package in report["dependencies"]:
        if "skip_reason" in package:
            return False
        for vuln in package["vulns"]:
            findings.append((package["name"].lower(), package["version"],
                             vuln["id"], vuln["fix_versions"]))
    return findings in ([("pillow", "13.0.0", key, [])] for key in (CVE, GHSA))


def main():
    audit = subprocess.run(
        [sys.executable, "-m", "pip_audit", "-r", "requirements.txt", "-f", "json"],
        stdout=subprocess.PIPE, check=False,
    )
    report = json.loads(audit.stdout)
    for dep in report["dependencies"]:
        if "skip_reason" in dep:
            print(f"Audit incomplete for {dep['name']}")
            sys.exit(1)
        for vuln in dep["vulns"]:
            print(dep["name"], dep["version"], vuln["id"], vuln["fix_versions"])
    if audit.returncode == 1 and os.getenv("GITHUB_EVENT_NAME") == "schedule" and known_only(report):
        msg = f"Audit failed only on Pillow 13.0.0 ({CVE}). Waiting for a patch."
        print(f"::warning::{msg}")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            print(msg, file=summary)
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print("repeat=true", file=output)
    sys.exit(audit.returncode)


if __name__ == "__main__":
    main()
