"""Exact run and mandatory job verification; GitHub API is simulated."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("updater", Path(__file__).resolve().parents[2] / "actualizar_nexos.py")
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)
BA = "a" * 40
HE = "b" * 40


class ReleaseActions(unittest.TestCase):
    def setUp(self):
        self.good = {"id": 5, "event": "pull_request_target",
                     "path": updater.RELEASE_WORKFLOW, "head_sha": BA, "head_branch": "stable",
                     "display_title": f"NexOS package candidate {HE}",
                     "actor": {"login": "nez"}, "head_repository": {"full_name": updater.GITHUB_REPO},
                     "status": "completed", "conclusion": "success"}

    def api(self, root, endpoint, **kwargs):
        if endpoint.endswith("/jobs"):
            return {"jobs": [{"name": job, "status": "completed", "conclusion": "success"}
                             for job in updater.RELEASE_JOBS]}
        return {"workflow_runs": [self.good]}

    def test_exact_run_and_every_job(self):
        with patch.object(updater, "github_api", side_effect=self.api):
            self.assertEqual(updater.verify_completed_run(Path("."), BA, HE), self.good)

    def test_skip_not_success(self):
        def skip(root, endpoint, **kwargs):
            result = self.api(root, endpoint, **kwargs)
            if endpoint.endswith("/jobs"):
                result["jobs"][0]["conclusion"] = "skipped"
            return result
        with patch.object(updater, "github_api", side_effect=skip), self.assertRaises(updater.UpdateError):
            updater.verify_completed_run(Path("."), BA, HE)

    def test_other_head_base_workflow_actor_or_event_rejected(self):
        for key,value in (("head_sha", "c"*40), ("display_title", "NexOS package candidate other"),
                          ("event", "push"), ("actor", {"login": "stranger"}),
                          ("head_repository", {"full_name": "someone/fork"}),
                          ("path", ".github/workflows/unrelated.yml"), ("head_branch", "main")):
            with self.subTest(key=key):
                old = self.good[key]
                self.good[key] = value
                with patch.object(updater, "github_api", side_effect=self.api), self.assertRaises(updater.UpdateError):
                    updater.verify_completed_run(Path("."), BA, HE)
                self.good[key] = old
