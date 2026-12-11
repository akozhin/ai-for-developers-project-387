"""Capture read-only Calendar smoke checks and publish verified model findings."""
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from review_context import paginated

CHECKS = [
    ("home", "/", "text/html"),
    ("health", "/health", "application/json"),
    ("event_types", "/api/v1/event-types", "application/json"),
]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def target_url(value):
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username or
        parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment
    ):
        raise ValueError("Set APP_URL to the application's HTTPS origin.")
    return parsed.geturl().rstrip("/")


def probe(opener, base, check):
    name, path, expected_type = check
    result = {"code": name, "path": path}
    try:
        request = urllib.request.Request(base + path, headers={"Accept": expected_type})
        with opener.open(request, timeout=30) as response:
            result["status"] = response.status
            media_type = response.headers.get_content_type()
            result["result"] = "passed" if response.status == 200 and media_type == expected_type else "failed"
            if result["result"] == "passed" and expected_type == "application/json":
                try:
                    body = json.loads(response.read(65537))
                    valid = isinstance(body, dict) and (
                        body.get("status") == "ok" if name == "health"
                        else isinstance(body.get("items"), list)
                    )
                except (ValueError, UnicodeError):
                    valid = False
                if not valid:
                    result["result"] = "failed"
                    result["detail"] = "unexpected JSON shape"
    except urllib.error.HTTPError as error:
        result.update(status=error.code, result="failed")
    except (OSError, ValueError):
        result["result"] = "unavailable"
    return result


def collect(mode, destination):
    if mode == "sample":
        report = {"mode": "sample", "target": "учебный отчёт", "checks": [
            {"code": "home", "path": "/", "status": 503, "result": "failed"},
        ]}
    else:
        if mode == "local":
            base = "http://127.0.0.1:8123"
            target = f"изолированный календарь · {os.environ['GH_REPO']}"
            revision = os.environ["GITHUB_SHA"]
        else:
            base = target = target_url(os.environ.get("APP_URL", ""))
            revision = None
        opener = urllib.request.build_opener(NoRedirect)
        report = {
            "mode": mode, "target": target, "revision": revision,
            "checks": [probe(opener, base, check) for check in CHECKS],
        }
    Path(destination).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


def prompt(report, destination):
    instructions = (
        "Разбери приложенный машиночитаемый отчёт календаря. Верни ровно JSON с полями "
        '{ "summary": "вывод", "findings": [{ "code": "ключ из отчёта", '
        '"title": "проблема", "action": "следующее действие" }] }. '
        "Включи в findings только проверки со значением failed, по одной на каждый код. "
        "Unavailable означает отсутствие данных, укажи это в выводе. Если режим sample, "
        "явно назови результат учебным. Пиши на русском, без упоминаний аккаунтов и Markdown. "
        "URL отчёта и ссылки приложит workflow. Используй только сведения из отчёта.\n\n"
    )
    Path(destination).write_text(instructions + Path(report).read_text())


def verified_findings(report, answer):
    candidate = answer.strip()
    fenced = re.fullmatch(r"```(?:json)?\s+(.+?)\s*```", candidate, re.DOTALL)
    data = json.loads(fenced[1] if fenced else candidate)
    summary = safe_text(data["summary"], 800)
    expected = {check["code"]: check for check in report["checks"] if check["result"] == "failed"}
    findings = {}
    for item in data["findings"]:
        code = item["code"]
        if code not in expected or code in findings:
            raise ValueError("The audit answer has an unexpected or duplicate finding.")
        findings[code] = (safe_text(item["title"], 110), safe_text(item["action"], 500), expected[code])
    if expected.keys() != findings.keys():
        raise ValueError("The audit answer omitted a failed check.")
    return summary, findings


def safe_text(value, max_length):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError("Unexpected audit text.")
    # Keep model-produced text inert in public issue bodies.
    return " ".join(value.split()).replace("<", "&lt;").replace(">", "&gt;").replace("@", "@\u200b")


def identity(report, code):
    digest = hashlib.sha256(f"{report['mode']}:{report['target']}:{code}".encode()).hexdigest()[:20]
    return f"<!-- calendar-audit:{digest} -->"


def existing_markers(issues):
    return {
        marker: issue
        for issue in issues
        if issue.get("user", {}).get("login") == "github-actions[bot]" and "pull_request" not in issue
        for marker in re.findall(r"^<!-- calendar-audit:[a-z0-9-]+ -->$", issue.get("body") or "", re.MULTILINE)
    }


def publish(report_path, answer_path):
    report = json.loads(Path(report_path).read_text())
    summary, findings = verified_findings(report, Path(answer_path).read_text())
    repository = os.environ["GH_REPO"]
    run = f"{os.environ['GITHUB_SERVER_URL']}/{repository}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    pages = paginated(f"repos/{repository}/issues?state=all&per_page=100")
    markers = existing_markers(issue for page in pages for issue in page)
    outcomes = []

    for code, (title, action, check) in findings.items():
        marker = identity(report, code)
        if marker in markers:
            outcomes.append(f"Найден существующий issue #{markers[marker]['number']} для {code}.")
            continue
        label = "Учебный аудит" if report["mode"] == "sample" else "Аудит календаря"
        revision = report.get("revision")
        version = f"Версия календаря: `{revision}`\n\n" if revision else ""
        body = (
            f"{marker}\n\n{label} · Цель: {report['target']}\n\n"
            f"Проверка: `{check['path']}` · HTTP {check['status']}\n\n"
            f"{version}"
            f"Наблюдение: {title}\n\nСледующее действие: {action}\n\n"
            f"[Прогон и исходный отчёт]({run})\n"
        )
        url = subprocess.check_output(
            ["gh", "issue", "create", "--title", f"{label} · {title}", "--body-file", "-"],
            input=body, text=True,
        ).strip()
        outcomes.append(f"Создан issue для {code} · {url}")

    if report["mode"] != "sample":
        status = "-".join(item["result"] for item in report["checks"])
        journal_marker = identity(report, "journal")
        status_marker = f"<!-- calendar-audit-status:{status} -->"
        entry = f"{status_marker}\n\nЦель: {report['target']}\n\n{summary}\n\n[Прогон и исходный отчёт]({run})\n"
        if journal_marker not in markers:
            subprocess.run(
                ["gh", "issue", "create", "--title", "Журнал аудита календаря", "--body-file", "-"],
                input=f"{journal_marker}\n\n{entry}", text=True, check=True,
            )
        else:
            journal = markers[journal_marker]
            comments = paginated(f"repos/{repository}/issues/{journal['number']}/comments?per_page=100")
            latest = [comment["body"] for page in comments for comment in page
                      if comment["user"]["login"] == "github-actions[bot]"]
            if status_marker not in (latest[-1] if latest else journal["body"]):
                subprocess.run(
                    ["gh", "issue", "comment", str(journal["number"]), "--body-file", "-"],
                    input=entry, text=True, check=True,
                )
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as stream:
        stream.write("\n".join(["## Аудит календаря", "", summary, "", *outcomes, "", f"[Отчёт запуска]({run})", ""]))


if __name__ == "__main__":
    {"collect": collect, "prompt": prompt, "publish": publish}[sys.argv[1]](*sys.argv[2:])
