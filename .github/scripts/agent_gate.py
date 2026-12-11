"""Gate model calls using immutable Actions metadata, never PR comments."""
import json
import os
import subprocess
import sys
from pathlib import Path

PR_BUDGET = 4
REVIEW_BUDGET = 5


def gh_api(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", endpoint], text=True))


def run_history(workflow):
    endpoint = f"repos/{os.environ['GH_REPO']}/actions/workflows/{workflow}/runs"
    pages = subprocess.check_output(
        ["gh", "api", "--paginate", "--slurp", f"{endpoint}?per_page=100"],
        text=True,
    )
    return (run for page in json.loads(pages) for run in page["workflow_runs"])


def prior_attempts(runs, title, run_id, attempt, events):
    """Count earlier attempts, including reruns, cancellations and timeouts.

    Count other active/completed runs conservatively. Queued runs also consume
    capacity when they precede the current run.
    """
    return attempt - 1 + sum(
        run["run_attempt"]
        for run in runs
        if run["id"] != run_id
        and run["display_title"] == title
        and run["event"] in events
        and (run["id"] < run_id or run["status"] not in {"queued", "pending", "waiting", "requested"})
    )


def output(name, value):
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        stream.write(f"{name}={value}\n")


def get_pr():
    return gh_api(f"repos/{os.environ['GH_REPO']}/pulls/{int(os.environ['NUMBER'])}")


def same_repository(pr):
    repository = pr["head"]["repo"]
    return bool(repository and repository["full_name"] == os.environ["GH_REPO"])


def gate(mode):
    if mode == "interactive" and os.environ["IS_PR"] != "true":
        output("allowed", "true")
        return
    pr = get_pr()
    if pr["state"] != "open" or not same_repository(pr):
        return
    output("sha", pr["head"]["sha"])
    if mode == "review":
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        if event["pull_request"]["head"]["sha"] != pr["head"]["sha"]:
            return
        workflow, prefix, limit = "opencode-review.yml", "OpenCode review", REVIEW_BUDGET
        events = {"pull_request"}
    else:
        workflow, prefix, limit = "opencode.yml", "OpenCode request", PR_BUDGET
        events = {"issue_comment", "pull_request_review_comment"}
    count = prior_attempts(
        run_history(workflow),
        f"{prefix} #{pr['number']}",
        int(os.environ["GITHUB_RUN_ID"]),
        int(os.environ["GITHUB_RUN_ATTEMPT"]),
        events,
    )
    print(f"PR #{pr['number']}: {count} earlier attempts, limit {limit}")
    if count >= limit:
        output("reason", "limit_exhausted")
        return
    output("allowed", "true")


def report():
    pr = get_pr()
    if not same_repository(pr):
        return
    reason = os.environ["REASON"]
    sha = os.environ.get("CHECKED_SHA") or pr["head"]["sha"]
    run = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GH_REPO']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    body = f"OpenCode · нужен человек · `{reason}`\n\nПроверяемый SHA: `{sha}`\n\n[Лог Actions]({run})"
    subprocess.run(
        ["gh", "pr", "comment", os.environ["NUMBER"], "--body-file", "-"],
        text=True, input=body, check=True,
    )


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "report":
        report()
    else:
        gate(command)
