import json
import unittest
from copy import deepcopy
from pathlib import Path

from autodroid_compiler import CompileError, compile_manifest, verify_manifest

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


class CompilerTests(unittest.TestCase):
    def setUp(self):
        self.app = load("examples/calendar.app.json")
        self.script = load("examples/create_event.script.json")
        self.policy = load("policy.json")

    def compile(self):
        return compile_manifest(
            self.app, self.script, self.policy, created_at="2026-09-04T00:00:00+00:00"
        )

    def test_compiles_bound_manifest(self):
        manifest = self.compile()
        self.assertEqual(manifest["state"], "proposed")
        self.assertFalse(manifest["policy"]["direct_model_execution"])
        self.assertTrue(verify_manifest(manifest))
        self.assertEqual(manifest["steps"][0]["executor"], "closepaw.native.v1")

    def test_external_write_requires_approval(self):
        manifest = self.compile()
        self.assertTrue(manifest["steps"][-1]["requires_approval"])

    def test_unknown_target_fails_closed(self):
        script = deepcopy(self.script)
        script["steps"][0]["target"] = "missing.button"
        with self.assertRaisesRegex(CompileError, "unknown target"):
            compile_manifest(self.app, script, self.policy)

    def test_unsupported_action_fails_closed(self):
        script = deepcopy(self.script)
        script["steps"][0]["action"] = "shell"
        with self.assertRaisesRegex(CompileError, "unsupported action"):
            compile_manifest(self.app, script, self.policy)

    def test_blocked_app_fails_closed(self):
        app = deepcopy(self.app)
        script = deepcopy(self.script)
        app["app_id"] = script["app_id"] = "com.example.banking"
        with self.assertRaisesRegex(CompileError, "blocked application"):
            compile_manifest(app, script, self.policy)

    def test_tampering_breaks_manifest_hash(self):
        manifest = self.compile()
        manifest["steps"][0]["action"] = "swipe"
        self.assertFalse(verify_manifest(manifest))

    def test_step_limit_enforced(self):
        script = deepcopy(self.script)
        script["steps"] = script["steps"] * 7
        with self.assertRaisesRegex(CompileError, "max_steps"):
            compile_manifest(self.app, script, self.policy)


if __name__ == "__main__":
    unittest.main()
