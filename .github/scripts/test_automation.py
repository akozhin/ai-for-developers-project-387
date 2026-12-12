import io
import json
import unittest
from unittest.mock import patch

import agent_gate
import audit
import model_run
import review_context


class BudgetTests(unittest.TestCase):
    def test_counts_attempts_from_both_comment_channels_and_ignores_other_prs(self):
        runs = [
            {"id": 10, "display_title": "OpenCode request #42", "event": "issue_comment",
             "status": "completed", "run_attempt": 2},
            {"id": 11, "display_title": "OpenCode request #43", "event": "issue_comment",
             "status": "completed", "run_attempt": 9},
            {"id": 12, "display_title": "OpenCode request #42", "event": "pull_request_review_comment",
             "status": "completed", "run_attempt": 1},
            {"id": 14, "display_title": "OpenCode request #42", "event": "issue_comment",
             "status": "pending", "run_attempt": 1},
        ]
        self.assertEqual(agent_gate.prior_attempts(
            runs, "OpenCode request #42", 13, 2,
            {"issue_comment", "pull_request_review_comment"},
        ), agent_gate.PR_BUDGET)

    def test_exhausted_gate_denies_before_model_step(self):
        pr = {
            "state": "open", "head": {"repo": {"full_name": "owner/calendar"}, "sha": "abc"},
            "number": 42,
        }
        environment = {
            "GH_REPO": "owner/calendar", "IS_PR": "true", "GITHUB_RUN_ID": "20",
            "GITHUB_RUN_ATTEMPT": "5",
        }
        with patch.dict("os.environ", environment):
            with patch.object(agent_gate, "get_pr", return_value=pr), \
                 patch.object(agent_gate, "run_history", return_value=[]), \
                 patch.object(agent_gate, "output") as output:
                agent_gate.gate("interactive")
        output.assert_any_call("reason", "limit_exhausted")
        self.assertNotIn(("allowed", "true"), [call.args for call in output.call_args_list])

    def test_fork_exits_before_reading_budget(self):
        with patch.dict("os.environ", {"IS_PR": "true", "GH_REPO": "owner/main"}):
            with patch.object(agent_gate, "get_pr", return_value={
                "state": "open", "head": {"repo": {"full_name": "other/main"}},
            }), patch.object(agent_gate, "run_history") as history:
                agent_gate.gate("interactive")
        history.assert_not_called()


class AuditTests(unittest.TestCase):
    report = {"mode": "sample", "target": "sample", "checks": [
        {"code": "home", "result": "failed"}, {"code": "health", "result": "unavailable"},
    ]}

    def test_finding_requires_a_failed_check(self):
        answer = {"summary": "Учебный", "findings": [
            {"code": "health", "title": "Ошибка", "action": "Проверить"},
        ]}
        with self.assertRaises(ValueError):
            audit.verified_findings(self.report, json.dumps(answer))
        answer["findings"][0]["code"] = "home"
        self.assertEqual(list(audit.verified_findings(self.report, json.dumps(answer))[1]), ["home"])

    def test_only_bot_finding_is_used_for_deduplication(self):
        marker = audit.identity(self.report, "home")
        records = [
            {"body": marker, "number": 1, "user": {"login": "someone"}},
            {"body": marker, "number": 2, "user": {"login": "github-actions[bot]"}, "state": "closed"},
        ]
        self.assertEqual(audit.existing_markers(records)[marker]["number"], 2)
        self.assertNotEqual(marker, audit.identity({**self.report, "mode": "live"}, "home"))


class ReviewTests(unittest.TestCase):
    def test_collects_local_issue_numbers(self):
        with patch.object(review_context, "REPO", "owner/project"):
            result = review_context.local_references(
                "See #10, https://github.com/owner/project/issues/12#issuecomment-22 "
                "and https://github.com/external/project/issues/550."
            )
        self.assertEqual(result, {10, 12})

    def test_extracts_only_text_and_rejects_error_events(self):
        stream = '{"type":"text","part":{"text":"Результат"}}'
        self.assertEqual(model_run.answer_from_events(stream), "Результат")
        with self.assertRaises(ValueError):
            model_run.answer_from_events(stream + '\n{"type":"error"}')

    def test_expired_key_is_reported_without_echoing_provider_output(self):
        diagnostic = "APIError: API key expired. internal-only-details"
        with patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(model_run.report_failure(diagnostic), 22)
        self.assertIn("OPENROUTER_API_KEY", stderr.getvalue())
        self.assertNotIn("internal-only-details", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
