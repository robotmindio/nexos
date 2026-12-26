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
        self.good = {"id": 5, "event": "push",
                     "path": updater.RELEASE_WORKFLOW, "head_sha": HE, "head_branch": updater.STAGING_BRANCH,
                     "display_title": f"NexOS package candidate {HE}",
                     "actor": {"login": "nez"}, "head_repository": {"full_name": updater.GITHUB_REPO},
                     "status": "completed", "conclusion": "success"}

    def api(self, root, endpoint, **kwargs):
        if endpoint.endswith("/jobs"):
            return {"jobs": [{"name": job, "status": "completed", "conclusion": "success"}
                             for job in updater.RELEASE_JOBS]}
        return {"workflow_runs": [self.good]}

    def test_exact_run_and_every_job(self):
        with patch.object(updater, "github_api", side_effect=self.api), \
                patch.object(updater, "candidate_base", return_value=BA), \
                patch.object(updater, "remote_head", return_value=BA):
            self.assertEqual(updater.verify_completed_run(Path("."), BA, HE), self.good)

    def test_skip_not_success(self):
        def skip(root, endpoint, **kwargs):
            result = self.api(root, endpoint, **kwargs)
            if endpoint.endswith("/jobs"):
                result["jobs"][0]["conclusion"] = "skipped"
            return result
        with patch.object(updater, "github_api", side_effect=skip), \
                patch.object(updater, "candidate_base", return_value=BA), \
                patch.object(updater, "remote_head", return_value=BA), self.assertRaises(updater.UpdateError):
            updater.verify_completed_run(Path("."), BA, HE)

    def test_other_head_base_workflow_actor_or_event_rejected(self):
        for key,value in (("head_sha", "c"*40), ("display_title", "NexOS package candidate other"),
                          ("event", "pull_request_target"), ("actor", {"login": "stranger"}),
                          ("head_repository", {"full_name": "someone/fork"}),
                          ("path", ".github/workflows/unrelated.yml"), ("head_branch", "main")):
            with self.subTest(key=key):
                old = self.good[key]
                self.good[key] = value
                with patch.object(updater, "github_api", side_effect=self.api), \
                        patch.object(updater, "candidate_base", return_value=BA), \
                        patch.object(updater, "remote_head", return_value=BA), self.assertRaises(updater.UpdateError):
                    updater.verify_completed_run(Path("."), BA, HE)
                self.good[key] = old


    def test_candidate_push_is_leased_only_for_staging(self):
        calls = []
        def run(args, root, *, capture=False):
            calls.append(args)
        result = dict(self.good, html_url="https://github.com/robotmindio/nexos/actions/runs/5")
        def heads(root, branch):
            return BA if branch == updater.TARGET_BRANCH else "c"*40
        with patch.object(updater, "prepare_candidate", return_value=HE), \
                patch.object(updater, "candidate_base", return_value=BA), \
                patch.object(updater, "git_probe", return_value=updater.REPOSITORY_URL), \
                patch.object(updater, "remote_head", side_effect=heads), \
                patch.object(updater, "exact_run", side_effect=[None, result]), \
                patch.object(updater, "verify_completed_run", return_value=result), \
                patch.object(updater, "run", side_effect=run):
            self.assertEqual(updater.qualify_candidate(Path("."), BA, "update/packages-test"), HE)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][-1], f"{HE}:refs/heads/update/packages-test")
        self.assertNotIn("--force", " ".join(calls[0]))
        self.assertIn(f"--force-with-lease=refs/heads/release-candidate:{'c'*40}", calls[1])
        self.assertEqual(calls[1][-1], f"{HE}:refs/heads/release-candidate")

    def test_resume_existing_run_does_not_push_again(self):
        result = dict(self.good, html_url="https://github.com/robotmindio/nexos/actions/runs/5")
        with patch.object(updater, "prepare_candidate", return_value=HE), \
                patch.object(updater, "candidate_base", return_value=BA), \
                patch.object(updater, "git_probe", return_value=updater.REPOSITORY_URL), \
                patch.object(updater, "remote_head", return_value=BA), \
                patch.object(updater, "exact_run", return_value=result), \
                patch.object(updater, "verify_completed_run", return_value=result), \
                patch.object(updater, "run") as run:
            self.assertEqual(updater.qualify_candidate(Path("."), BA, "update/packages-test"), HE)
            run.assert_not_called()
