"""Static HTML dashboard of the application pipeline."""
from __future__ import annotations

import html
import json
from pathlib import Path

from . import config
from .db import DB

ORDER = ["tailored", "manual", "applied", "interview", "offer", "scored", "new", "low_fit", "rejected", "skipped", "closed", "filtered"]
COLORS = {"tailored": "#2563eb", "applied": "#16a34a", "interview": "#9333ea", "offer": "#ca8a04", "manual": "#ea580c",
          "rejected": "#6b7280", "low_fit": "#9ca3af", "filtered": "#d1d5db", "scored": "#0891b2", "new": "#0ea5e9",
          "skipped": "#9ca3af", "closed": "#9ca3af"}


def build(db: DB, path: Path | None = None) -> Path:
    path = path or config.OUTPUT_DIR / "dashboard.html"
    rows = db.all()
    counts = db.counts()
    applied = sum(counts.get(s, 0) for s in ("applied", "interview", "offer", "rejected"))
    interviews = sum(counts.get(s, 0) for s in ("interview", "offer"))
    rate = f"{100 * interviews / applied:.0f}%" if applied else "–"
    e = lambda s: html.escape(str(s or ""))

    def row_html(r):
        d = json.loads(r["data"])
        link = d.get("apply_url") or d.get("url")
        packet = r["packet_dir"]
        ats_cell = f"{r['ats_before']:.0f}→<b>{r['ats_after']:.0f}</b>" if r["ats_after"] is not None else ""
        pk = f'<a href="{e(Path(packet).as_uri())}/README.md">packet</a>' if packet else ""
        return (f"<tr data-status='{e(r['status'])}'><td>{r['id']}</td>"
                f"<td><span class=pill style='background:{COLORS.get(r['status'],'#999')}'>{e(r['status'])}</span></td>"
                f"<td><a href='{e(link)}' target=_blank>{e(r['title'])}</a></td><td>{e(r['company'])}</td>"
                f"<td>{'' if r['fit_score'] is None else int(r['fit_score'])}</td><td>{ats_cell}</td>"
                f"<td>{e(d.get('source'))}</td><td>{e(d.get('posted_at'))}</td><td>{pk}</td>"
                f"<td class=notes>{e((r['fit_reasons'] or '')[:220])}<br><i>{e((r['notes'] or '')[:200])}</i></td></tr>")

    rows = sorted(rows, key=lambda r: (ORDER.index(r["status"]) if r["status"] in ORDER else 99, -(r["fit_score"] or 0)))
    buttons = "".join(f"<button onclick=\"f('{s}')\">{s} ({counts.get(s,0)})</button>" for s in ORDER if counts.get(s))
    doc = f"""<!doctype html><meta charset=utf-8><title>jobbot dashboard</title>
<style>body{{font:14px system-ui;margin:24px;color:#111}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #eee;padding:6px;text-align:left;vertical-align:top}}th{{background:#f8fafc}}
.pill{{color:#fff;border-radius:10px;padding:2px 8px;font-size:12px}}.notes{{font-size:12px;color:#555;max-width:420px}}
.kpi{{display:inline-block;margin-right:28px}}.kpi b{{font-size:26px;display:block}}button{{margin:2px;padding:4px 10px}}</style>
<h1>Job search pipeline</h1>
<div class=kpi><b>{counts.get('tailored',0)}</b>ready to apply</div><div class=kpi><b>{applied}</b>applied</div>
<div class=kpi><b>{interviews}</b>interviews</div><div class=kpi><b>{rate}</b>interview rate</div>
<p>{buttons}<button onclick="f('')">all</button></p>
<table><tr><th>#</th><th>Status</th><th>Role</th><th>Company</th><th>Fit</th><th>ATS %</th><th>Source</th><th>Posted</th><th></th><th>Notes</th></tr>
{''.join(row_html(r) for r in rows)}</table>
<script>function f(s){{document.querySelectorAll('tr[data-status]').forEach(t=>t.style.display=(!s||t.dataset.status==s)?'':'none')}}
f('tailored')</script>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc)
    return path
