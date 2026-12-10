"""Developer task list export (CSV opens in Excel / Google Sheets and imports into ClickUp or Trello)."""
import csv
import io


def tasks_csv(issues: list) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Priority", "Category", "Severity", "Module", "Task", "Fix", "Scope", "Affected URLs", "Effort (1-5)", "Confidence", "Data source", "Example URLs"])
    for i in issues:
        tfix = (i.templates or {}).get("fix") or []
        scope = ("Template: " + "; ".join(f"{t['name']} {t['pattern']} ({t['hits']}/{t['total']})" for t in tfix)) if tfix else ("Individual URLs" if i.pages else "Site wide")
        w.writerow([i.priority, i.category, i.severity, i.module, i.title, i.fix, scope, len(i.pages or []), i.effort, i.confidence, i.source, " | ".join((i.pages or [])[:5])])
    return "﻿" + buf.getvalue()
