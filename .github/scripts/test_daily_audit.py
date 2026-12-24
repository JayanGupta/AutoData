import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import daily_audit as audit


class DailyAuditTest(unittest.TestCase):
    def check(self, vulns, repeat=False, event="schedule", code=1, **extra):
        dep = dict(name="Pillow", version="13.0.0", vulns=vulns)
        dep.update(extra)
        result = subprocess.CompletedProcess([], code, json.dumps({"dependencies": [dep]}))
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "out"
            with patch.dict(os.environ, GITHUB_EVENT_NAME=event, GITHUB_OUTPUT=str(output),
                            GITHUB_STEP_SUMMARY=str(Path(folder) / "summary")), patch.object(
                                subprocess, "run", return_value=result):
                with self.assertRaises(SystemExit) as exit_info:
                    audit.main()
            self.assertEqual(exit_info.exception.code, code)
            self.assertEqual(output.exists(), repeat)

    def test_filter(self):
        known = {"id": audit.CVE, "fix_versions": []}
        other = {"id": "other", "fix_versions": []}
        self.check([known], repeat=True)
        self.check([known, other])
        self.check([other])
        self.check([known], version="13.0.1")
        self.check([known], name="another")
        self.check([known], skip_reason="unavailable")
        self.check([known], event="workflow_dispatch")
        self.check([known], code=2)
        self.check([dict(known, fix_versions=["13.0.1"])])
        self.check([], code=0)
