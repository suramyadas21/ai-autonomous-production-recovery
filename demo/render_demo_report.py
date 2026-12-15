"""Render a safe, self-contained HTML view of an SME demo JSON report."""

from __future__ import annotations

import html
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any


_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)\b(authorization|proxy-authorization|[\w-]*api[_-]?key|"
    r"[\w-]*(?:access[_-]?|refresh[_-]?)?token|[\w-]*credential[\w-]*|"
    r"[\w-]*secret[\w-]*|[\w-]*service[_-]?key|[\w-]*operator[_-]?key|"
    r"[\w-]*dispatch[_-]?key|password|passwd)"
    r"(\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_AUTHORIZATION_VALUE = re.compile(
    r"(?im)\b(proxy-authorization|authorization)\s*[:=]\s*(?:Bearer\s+)?[^\r\n]+"
)
_BEARER_TOKEN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_FINGERPRINT = re.compile(
    r"(?i)\b(?:sha-?256(?:_12)?|fingerprint)\s*[:=]\s*[0-9a-f]{8,64}"
)


def _safe_text(value: Any, fallback: str = "Not recorded") -> str:
    if value is None:
        return fallback
    if isinstance(value, str):
        text = str(value)
    elif isinstance(value, (int, float, bool)):
        text = str(value)
    else:
        return fallback
    runtime_secrets = sorted(
        {
            secret
            for name, secret in os.environ.items()
            if secret and len(secret) >= 4 and re.search(
                r"key|token|secret|password|credential", name, re.IGNORECASE
            )
        },
        key=len,
        reverse=True,
    )
    for secret in runtime_secrets:
        text = text.replace(secret, "[REDACTED]")
    text = _AUTHORIZATION_VALUE.sub(r"\1: [REDACTED]", text)
    text = _SENSITIVE_ASSIGNMENT.sub(r"\1\2[REDACTED]", text)
    text = _BEARER_TOKEN.sub("Bearer [REDACTED]", text)
    text = _FINGERPRINT.sub("fingerprint=[REDACTED]", text)
    return html.escape(text, quote=True)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _list_items(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _render_list(value: Any) -> str:
    items = [item for item in _list_items(value) if isinstance(item, (str, int, float, bool))]
    if not items:
        return "<p class=\"muted\">None recorded</p>"
    return "<ul>" + "".join(f"<li>{_safe_text(item)}</li>" for item in items) + "</ul>"


def _render_checks(title: str, validation: Any) -> str:
    data = _mapping(validation)
    results = _list_items(data.get("results"))
    rows = []
    for item in results:
        check = _mapping(item)
        raw_status = check.get("status")
        status = raw_status.upper() if isinstance(raw_status, str) else "NOT RECORDED"
        status_class = status.lower() if status in {"PASS", "FAIL"} else "unknown"
        error = check.get("error")
        rows.append(
            "<tr>"
            f"<td>{_safe_text(check.get('name'))}</td>"
            f"<td><span class=\"badge {status_class}\">{_safe_text(status)}</span></td>"
            f"<td>{_safe_text(error, '—') if error else '—'}</td>"
            "</tr>"
        )
    table = (
        "<table><thead><tr><th>SSR check</th><th>Result</th><th>Details</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>"
        if rows else "<p class=\"muted\">No SSR checks were recorded.</p>"
    )
    syntax = data.get("syntax_check_passed")
    syntax_text = "PASS" if syntax is True else "FAIL" if syntax is False else "NOT RUN"
    return (
        f"<section class=\"card\"><h2>{_safe_text(title)}</h2>"
        f"<div class=\"metrics\"><span>Tests: {_safe_text(data.get('tests_run'))}</span>"
        f"<span>Passed: {_safe_text(data.get('tests_passed'))}</span>"
        f"<span>Failed: {_safe_text(data.get('tests_failed'))}</span>"
        f"<span>Test exit: {_safe_text(data.get('test_exit_code'))}</span>"
        f"<span>Syntax: {_safe_text(syntax_text)}</span></div>{table}</section>"
    )


def _metric_count(validation: Any, key: str) -> int | None:
    value = _mapping(validation).get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _bar_width(value: int | None, total: int | None) -> int:
    if value is None or total is None or total <= 0:
        return 0
    return min(100, round(value * 100 / total))


def _render_comparison(pre_fix: Any, post_fix: Any, execution: Any) -> str:
    pre_run = _metric_count(pre_fix, "tests_run")
    pre_passed = _metric_count(pre_fix, "tests_passed")
    pre_failed = _metric_count(pre_fix, "tests_failed")
    post_run = _metric_count(post_fix, "tests_run")
    post_passed = _metric_count(post_fix, "tests_passed")
    post_failed = _metric_count(post_fix, "tests_failed")

    reproduced = pre_failed is not None and pre_failed > 0
    resolved = bool(
        reproduced
        and _mapping(execution).get("patch_applied") is True
        and post_run == 5
        and post_passed == 5
        and post_failed == 0
        and _mapping(post_fix).get("test_exit_code") == 0
        and _mapping(post_fix).get("syntax_check_passed") is True
    )
    if resolved:
        summary = "Defect reproduced before the patch and resolved in post-fix verification."
        summary_class = "comparison-resolved"
    elif reproduced and _mapping(post_fix).get("tests_run") is None:
        summary = "Defect reproduced before the patch; post-fix verification was not run."
        summary_class = "comparison-pending"
    elif reproduced:
        summary = "Defect reproduced; post-fix verification did not confirm resolution."
        summary_class = "comparison-failed"
    else:
        summary = "Review the recorded results; pre-fix defect reproduction is not established."
        summary_class = "comparison-pending"

    def card(title: str, run: int | None, passed: int | None, failed: int | None) -> str:
        total = run if run is not None else None
        return (
            f"<article class=\"comparison-card\"><h3>{_safe_text(title)}</h3>"
            f"<div class=\"comparison-counts\"><strong>{_safe_text(failed)} failures</strong>"
            f"<strong>{_safe_text(passed)} passes</strong></div>"
            f"<div class=\"result-bar\" role=\"img\" aria-label=\""
            f"{_safe_text(passed)} passes, {_safe_text(failed)} failures\">"
            f"<span class=\"bar-pass\" style=\"width:{_bar_width(passed, total)}%\"></span>"
            f"<span class=\"bar-fail\" style=\"width:{_bar_width(failed, total)}%\"></span></div>"
            f"<p class=\"muted\">{_safe_text(run)} checks run</p></article>"
        )

    return (
        "<section class=\"card\"><h2>Before and after</h2>"
        f"<p class=\"{summary_class}\">{_safe_text(summary)}</p>"
        "<div class=\"comparison-grid\">"
        + card("Pre-fix", pre_run, pre_passed, pre_failed)
        + card("Post-fix", post_run, post_passed, post_failed)
        + "</div></section>"
    )


def _render_timeline(report: Mapping[str, Any]) -> str:
    investigation = _mapping(report.get("investigation"))
    patch = _mapping(report.get("patch"))
    validation = _mapping(report.get("validation"))
    approval = _mapping(validation.get("approval"))
    execution = _mapping(report.get("execution"))
    pre_fix = _mapping(validation.get("pre_fix"))
    post_fix = _mapping(validation.get("post_fix"))
    decision = approval.get("operator_decision")
    applied = execution.get("patch_applied") is True

    incident_id = report.get("incident_id")
    incident_state = (
        ("complete", f"Registered · {_safe_text(incident_id)}")
        if incident_id else ("pending", "Not recorded")
    )
    investigation_state = (
        ("complete", "Findings returned by deterministic mock")
        if investigation.get("investigation_id") else ("pending", "Not recorded")
    )
    patch_state = (
        ("complete", "Patch proposal generated")
        if patch.get("patch_id") and patch.get("diff") else ("pending", "Not recorded")
    )
    pre_state = (
        ("complete", f"{_safe_text(pre_fix.get('tests_failed'))} failures reproduced")
        if pre_fix else ("pending", "Not run")
    )
    if decision == "APPROVED":
        approval_state = ("complete", "Operator explicitly approved")
    elif decision == "REJECTED":
        approval_state = ("rejected", "Operator explicitly rejected")
    else:
        approval_state = ("pending", "Decision not recorded")

    if applied:
        execution_state = ("complete", "Applied to temporary execution copy")
    elif decision == "APPROVED":
        execution_state = ("failed", "Approval recorded; patch was not applied successfully")
    else:
        execution_state = ("skipped", "Skipped; no approved execution")

    if post_fix:
        post_ok = (
            post_fix.get("test_exit_code") == 0
            and post_fix.get("tests_run") == 5
            and post_fix.get("tests_passed") == 5
            and post_fix.get("tests_failed") == 0
            and post_fix.get("syntax_check_passed") is True
        )
        post_state = (
            ("complete", "5/5 SSR and syntax passed")
            if post_ok else ("failed", "Verification failed")
        )
    else:
        post_state = ("skipped", "Not run")

    steps = (
        ("Incident", incident_state),
        ("Investigation", investigation_state),
        ("Patch Generation", patch_state),
        ("Pre-fix Validation", pre_state),
        ("Human Approval", approval_state),
        ("Disposable-copy Execution", execution_state),
        ("Post-fix Verification", post_state),
    )
    items = "".join(
        "<li class=\"timeline-step " + state + "\">"
        f"<span class=\"timeline-marker\" aria-hidden=\"true\"></span>"
        f"<div><strong>{_safe_text(title)}</strong><p>{detail}</p></div></li>"
        for title, (state, detail) in steps
    )
    return f"<section class=\"card\"><h2>Recovery timeline</h2><ol class=\"timeline\">{items}</ol></section>"


def render_demo_report(report: Mapping[str, Any]) -> str:
    """Render only reviewed report fields; unknown keys are never serialized."""
    incident = _mapping(report.get("incident"))
    investigation = _mapping(report.get("investigation"))
    patch = _mapping(report.get("patch"))
    validation = _mapping(report.get("validation"))
    approval = _mapping(validation.get("approval"))
    execution = _mapping(report.get("execution"))
    raw_status = report.get("status")
    final_status = raw_status.upper() if isinstance(raw_status, str) else "NOT RECORDED"
    status_class = final_status.lower() if final_status in {"SUCCESS", "FAILED", "REJECTED"} else "unknown"

    incident_fields = (
        ("Application", incident.get("application_name")),
        ("Environment", incident.get("environment")),
        ("Error type", incident.get("error_type")),
        ("Error message", incident.get("error_message")),
        ("Source", incident.get("source")),
        ("Incident ID", report.get("incident_id")),
        ("Timestamp", report.get("timestamp")),
    )
    incident_rows = "".join(
        f"<dt>{_safe_text(label)}</dt><dd>{_safe_text(value)}</dd>"
        for label, value in incident_fields
    )

    findings = _render_list(investigation.get("findings"))
    actions = _render_list(investigation.get("recommended_actions"))
    files = _render_list(investigation.get("relevant_files"))
    risks = _render_list(investigation.get("potential_risks"))
    diff = _safe_text(patch.get("diff"), "No patch diff was recorded.")
    copy_path = execution.get("execution_copy_path")
    if execution.get("patch_applied"):
        copy_info = (
            "Patch applied to the per-run temporary execution copy. The runner attempts "
            "cleanup at exit; cleanup failures are reported in the terminal output."
            + (f"<p><code>{_safe_text(copy_path)}</code></p>" if copy_path else "")
        )
    elif copy_path:
        copy_info = (
            "Operator approval was recorded, but patch application did not succeed. "
            "The temporary execution copy is subject to runner cleanup."
            f"<p><code>{_safe_text(copy_path)}</code></p>"
        )
    else:
        copy_info = "No patch was applied to an execution copy."

    evidence_source = investigation.get("evidence_source")
    if evidence_source == "supplied_fixture":
        investigation_label = "Deterministic mock investigation · supplied findings fixture"
    else:
        investigation_label = "Deterministic mock investigation"
    patch_label = _safe_text(patch.get("provider", "Deterministic mock patch generation"))
    report_link = report.get("json_report")
    report_link_html = (
        f"<p>JSON evidence: <a href=\"{_safe_text(report_link)}\">"
        f"{_safe_text(report_link)}</a></p>" if report_link else ""
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SME 2026 Demo Report</title>
<style>
:root {{ color-scheme: light; font-family: Segoe UI, Arial, sans-serif; color: #172033; background: #f3f6fb; }}
body {{ margin: 0; }} main {{ max-width: 1080px; margin: 0 auto; padding: 32px 20px 56px; }}
header, .card {{ background: #fff; border: 1px solid #dce3ee; border-radius: 14px; padding: 22px; margin-bottom: 18px; box-shadow: 0 2px 8px #1720330a; }}
h1, h2, p {{ margin-top: 0; }} h1 {{ margin-bottom: 8px; }} h2 {{ font-size: 1.1rem; }}
.muted {{ color: #64748b; }} .badge {{ display: inline-block; border-radius: 99px; padding: 5px 11px; font-weight: 700; }}
.success, .pass {{ background: #dcfce7; color: #166534; }} .failed, .fail {{ background: #fee2e2; color: #991b1b; }}
.rejected {{ background: #fef3c7; color: #92400e; }} .unknown {{ background: #e2e8f0; color: #334155; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 18px; }}
.comparison-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }}
.comparison-card {{ border: 1px solid #dce3ee; border-radius: 10px; padding: 16px; }}
.comparison-counts {{ display: flex; justify-content: space-between; gap: 10px; }}
.result-bar {{ display: flex; overflow: hidden; height: 13px; margin-top: 12px; border-radius: 99px; background: #e2e8f0; }}
.bar-pass {{ background: #16a34a; }} .bar-fail {{ background: #dc2626; }}
.comparison-resolved, .comparison-failed, .comparison-pending {{ padding: 12px 14px; border-radius: 9px; font-weight: 650; }}
.comparison-resolved {{ background: #dcfce7; color: #166534; }} .comparison-failed {{ background: #fee2e2; color: #991b1b; }}
.comparison-pending {{ background: #fef3c7; color: #92400e; }}
.timeline {{ display: flex; list-style: none; padding: 0; margin: 20px 0 4px; }}
.timeline-step {{ position: relative; flex: 1; min-width: 0; padding: 0 12px; }}
.timeline-step:not(:last-child)::after {{ content: ""; position: absolute; left: 30px; right: -8px; top: 12px; height: 3px; background: #cbd5e1; }}
.timeline-marker {{ position: relative; z-index: 1; display: block; width: 24px; height: 24px; margin-bottom: 10px; border: 3px solid #94a3b8; border-radius: 50%; background: #fff; }}
.timeline-step.complete .timeline-marker {{ border-color: #16a34a; background: #dcfce7; }}
.timeline-step.rejected .timeline-marker, .timeline-step.skipped .timeline-marker {{ border-color: #d97706; background: #fef3c7; }}
.timeline-step.failed .timeline-marker {{ border-color: #dc2626; background: #fee2e2; }}
.timeline-step strong {{ display: block; font-size: .9rem; }} .timeline-step p {{ margin: 5px 0 0; color: #64748b; font-size: .8rem; overflow-wrap: anywhere; }}
dl {{ display: grid; grid-template-columns: minmax(120px, .35fr) 1fr; gap: 9px 16px; }} dt {{ color: #64748b; }} dd {{ margin: 0; overflow-wrap: anywhere; }}
.metrics {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0 18px; }} .metrics span {{ background: #eef2f8; border-radius: 8px; padding: 7px 10px; }}
pre {{ margin: 0; padding: 16px; overflow: auto; background: #101827; color: #e5edf7; border-radius: 10px; font: 13px/1.5 Consolas, monospace; }}
table {{ width: 100%; border-collapse: collapse; }} th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }}
code {{ overflow-wrap: anywhere; }} .evidence {{ border-left: 4px solid #2563eb; padding-left: 14px; }}
@media (max-width: 760px) {{ .comparison-grid {{ grid-template-columns: 1fr; }} .timeline {{ display: block; }} .timeline-step {{ display: flex; gap: 12px; padding: 0 0 15px; }} .timeline-step:not(:last-child)::after {{ left: 10px; right: auto; top: 24px; bottom: 0; width: 3px; height: auto; }} .timeline-marker {{ flex: 0 0 18px; width: 18px; height: 18px; }} }}
</style>
</head>
<body><main>
<header><p class="muted">AI Production Recovery · SME 2026</p>
<h1>{_safe_text(report.get('demo_scenario', 'SME 2026 recovery demo'))}</h1>
<span class="badge {status_class}">{_safe_text(final_status)}</span>
<span class="muted">Process exit code: {_safe_text(report.get('process_exit_code'))}</span>
{report_link_html}</header>
{_render_timeline(report)}
{_render_comparison(validation.get('pre_fix'), validation.get('post_fix'), execution)}
<section class="card"><h2>Incident</h2><dl>{incident_rows}</dl></section>
<section class="card"><h2>Investigation</h2><p class="evidence">{_safe_text(investigation_label)}</p>
<p><strong>Finding:</strong> {_safe_text(investigation.get('probable_root_cause'))}</p>
<p><strong>Confidence:</strong> {_safe_text(investigation.get('confidence'))}</p>
<div class="grid"><div><h3>Findings</h3>{findings}</div><div><h3>Recommended actions</h3>{actions}</div>
<div><h3>Relevant files</h3>{files}</div><div><h3>Potential risks</h3>{risks}</div></div></section>
<section class="card"><h2>Proposed patch</h2><p>{_safe_text(patch.get('description'))}</p>
<p class="muted">{patch_label} · Risk: {_safe_text(patch.get('risk_level'))}</p><pre>{diff}</pre></section>
<section class="card"><h2>Human approval</h2><p><strong>{_safe_text(approval.get('operator_decision'))}</strong>
via {_safe_text(approval.get('method', 'terminal approval'))}. Approval remains an explicit human decision.</p>
<p>Investigation <code>requires_human_review</code> finding: <strong>{_safe_text(investigation.get('requires_human_review'))}</strong>.
This is an investigation finding only; it does not override the approval gate. Explicit operator approval is required for every patch execution.</p></section>
<section class="card"><h2>Execution</h2><p>{copy_info}</p>
<p>Patch application: {_safe_text(execution.get('git_apply_success'))}; exit code: {_safe_text(execution.get('git_apply_exit_code'))}</p></section>
{_render_checks('Pre-fix SSR verification · live Node.js execution', validation.get('pre_fix'))}
{_render_checks('Post-fix SSR verification · live Node.js execution', validation.get('post_fix'))}
<section class="card"><h2>Evidence boundaries</h2>
<ul><li>Investigation findings are produced by the deterministic mock and supplied findings fixture.</li>
<li>The browser console error is supplied sample evidence, not a browser capture from this run.</li>
<li>SSR checks shown above are actual Node.js executions recorded for this run.</li>
<li>React SSR verification is not full browser automation.</li></ul></section>
</main></body></html>"""


def write_demo_reports(report: dict[str, Any], json_path: Path) -> tuple[Path, Path]:
    """Write one uniquely named JSON/HTML report pair without overwriting evidence."""
    json_path = Path(json_path)
    html_path = json_path.with_suffix(".html")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    report["html_report"] = html_path.name
    report["json_report"] = json_path.name
    page = render_demo_report(report)

    # Write the HTML first so a JSON report is never left with a broken link.
    with html_path.open("x", encoding="utf-8", newline="\n") as output:
        output.write(page)
    with json_path.open("x", encoding="utf-8", newline="\n") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")
    return json_path, html_path


def main() -> int:
    """Render an existing JSON run report to a sibling HTML file."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="Existing SME demo JSON report")
    parser.add_argument("--output", type=Path, help="HTML output path (defaults to matching .html)")
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    destination = args.output or args.report.with_suffix(".html")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="\n") as output:
        output.write(render_demo_report(report))
    print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
