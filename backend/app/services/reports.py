"""Incident reports: a frozen snapshot, and its PDF rendering."""
from __future__ import annotations

import io
from datetime import datetime
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (Incident, IncidentActivity, IncidentEvidence, Investigation, InvestigationEvidence, Organization,
                      Report, User)
from .common import metric_def, next_ref
from .manuals import page_name


def create(s: Session, inc: Incident, inv: Investigation | None, by: str) -> Report:
    s.flush()
    d = inc.device
    evidence = s.scalars(select(InvestigationEvidence).where(InvestigationEvidence.investigation_id == inv.id)).all() if inv else []
    evidence = sorted(evidence, key=lambda e: int(e.key[1:]))
    triggers = s.scalars(select(IncidentEvidence).where(IncidentEvidence.incident_id == inc.id).order_by(IncidentEvidence.ts)).all()
    acts = s.scalars(select(IncidentActivity).where(IncidentActivity.incident_id == inc.id,
                                                    IncidentActivity.kind.in_(["opened", "severity", "acknowledged", "resolved", "escalated"]))).all()
    owner = s.get(User, inc.owner_id) if inc.owner_id else None
    timeline = [{"ts": t.ts.isoformat(), "source": "Alarm or log" if t.kind == "event" else "Detection", "text": t.summary}
                for t in triggers] + [{"ts": a.ts.isoformat(), "source": "Incident", "text": a.text} for a in acts]
    content = {
        "incident": {"id": inc.id, "ref": inc.ref, "title": inc.title, "severity": inc.severity, "status": inc.status,
                     "verification": inc.verification, "started_at": inc.started_at.isoformat(),
                     "detected_at": inc.detected_at.isoformat(),
                     "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
                     "resolution_note": inc.resolution_note, "confirmed_cause": inc.confirmed_cause,
                     "owner": owner.name if owner else None},
        "device": {"id": d.id, "external_id": d.external_id, "name": d.name, "type": d.device_type, "site": d.site.name,
                   "site_timezone": d.site.timezone, "asset_group": d.asset_group, "criticality": d.criticality,
                   "simulated": d.integration.is_simulated},
        "impact": d.impact_note,
        "timeline": sorted(timeline, key=lambda x: x["ts"]),
        "investigation": {"id": inv.id, "ref": inv.ref, "engine": inv.engine, "window": [inv.window_start.isoformat(), inv.window_end.isoformat()],
                          "findings": inv.findings} if inv else None,
        "manual": [{"key": e.key, **{k: e.data[k] for k in ("manual_id", "title", "page", "label", "section", "quote", "more", "reasons")}}
                   for e in evidence if e.kind == "manual"],
        "evidence": [{"key": e.key, "kind": e.kind, "ts": e.ts.isoformat() if e.ts else None, "title": e.title,
                      "ref_id": e.ref_id, "device_id": e.device_id,
                      "metric": metric_def(d, e.data["metric"]) if e.kind == "telemetry" else None} for e in evidence],
    }
    r = Report(org_id=inc.org_id, ref=next_ref(s, inc.org_id, "report", "RPT"), incident_id=inc.id,
               investigation_id=inv.id if inv else None, title=inc.title, content=content, generated_by=by)
    s.add(r)
    s.flush()
    return r


VERIFICATION = {"suspected": "Suspected, not verified", "verified": "Verified failure", "false_alarm": "False alarm"}


def render_pdf(r: Report, org: Organization, product: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ink, soft, line = colors.HexColor("#14191c"), colors.HexColor("#56626a"), colors.HexColor("#c9d0d3")
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=ink)
    small = ParagraphStyle("s", parent=base, fontSize=8, leading=11, textColor=soft)
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=17, leading=21, spaceAfter=3)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=12, spaceAfter=4, keepWithNext=1)

    def p(text, style=base):
        # Built-in PDF fonts are Latin-1; anything outside it is replaced rather than dropped silently.
        text = str(text).replace("“", '"').replace("”", '"').replace("’", "'").replace("→", "to").replace("≥", ">=")
        return Paragraph(escape(text.encode("cp1252", "replace").decode("cp1252")), style)

    def when(iso):
        return datetime.fromisoformat(iso).strftime("%d %b %Y %H:%M:%S UTC") if iso else "Not yet"

    def table(rows, widths, header=False):
        t = Table([[c if not isinstance(c, str) else p(c) for c in row] for row in rows], colWidths=widths, repeatRows=int(header))
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, line),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 3),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        return t

    c = r.content
    inc, dev, inv = c["incident"], c["device"], c["investigation"]
    f = inv["findings"] if inv else None
    out = [p(f"{org.name}  |  {r.ref}  |  generated {r.created_at:%d %b %Y %H:%M UTC}", small), Spacer(1, 6),
           p(f"{inc['ref']}: {inc['title']}", h1)]
    if dev["simulated"]:
        out.append(p("Demonstration data from a simulated source.", small))
    out += [Spacer(1, 6), table([
        [p("Severity", small), inc["severity"].capitalize(), p("Status", small), inc["status"].capitalize()],
        [p("Affected system", small), f"{dev['external_id']} {dev['name']}", p("Site", small), dev["site"]],
        [p("Started", small), when(inc["started_at"]), p("Detected", small), when(inc["detected_at"])],
        [p("Verification", small), VERIFICATION[inc["verification"]], p("Owner", small), inc["owner"] or "Unassigned"],
    ], [26 * mm, 60 * mm, 24 * mm, 60 * mm])]

    def cite(x):
        return f"{x['statement']} [{', '.join(x['evidence'])}]"

    if f:
        out += [p("Summary", h2), p(f["summary"])]
        if f["immediate_explanation"]:
            out += [p("Immediate explanation", h2), p(cite(f["immediate_explanation"]))]
        out += [p("Observed facts", h2)] + ([p("- " + cite(x)) for x in f["observed_facts"]] or [p("None recorded.")])
        out.append(p("Probable causes (not confirmed)", h2))
        for cause in f["causes"]:
            out.append(KeepTogether([p(f"{cause['title']} (confidence: {cause['confidence']})",
                                       ParagraphStyle("c", parent=base, fontName="Helvetica-Bold")), p(cause["explanation"]),
                                     *[p("For: " + cite(x), small) for x in cause["supporting"]],
                                     *[p("Against: " + cite(x), small) for x in cause["contradicting"]], Spacer(1, 5)]))
        if not f["causes"]:
            out.append(p("The evidence is not sufficient to suggest a cause."))
        if c.get("manual"):  # reports made before manuals existed do not have this
            quote = ParagraphStyle("q", parent=base, leftIndent=8, borderPadding=(2, 0, 2, 6), spaceAfter=7)
            out.append(p("What the manual says", h2))
            for m in c["manual"]:
                where = f"{m['title']}, {page_name(m['page'], m['label'])}" + (f", {m['section']}" if m["section"] else "")
                out.append(KeepTogether([p(f"{where} [{m['key']}]", ParagraphStyle("mt", parent=base, fontName="Helvetica-Bold")),
                                         p(f"Looked up for: {'; '.join(m['reasons'])}", small), p(f"“{m['quote']}”{' Continues on the page.' if m['more'] else ''}", quote)]))
            out.append(p("Quoted word for word from the manual. It is general advice for this equipment, not a record of what happened.", small))
        out += [p("Unknowns", h2)] + ([p("- " + u) for u in f["unknowns"]] or [p("None recorded.")])
        out += [p("Recommended actions", h2)] + [p(f"{n}. {a['step']} ({a['rationale']})") for n, a in enumerate(f["actions"], 1)]
    if c["impact"]:
        out += [p("Potential operational impact", h2), p(c["impact"])]
    if inc["confirmed_cause"] or inc["resolution_note"]:
        out += [p("Resolution", h2), p(f"Confirmed cause: {inc['confirmed_cause'] or 'not recorded'}"), p(inc["resolution_note"])]
    out += [p("Event timeline", h2), table([[p(when(t["ts"]), small), p(t["source"], small), t["text"]] for t in c["timeline"][:60]] or [["No entries."]],
                                           [38 * mm, 24 * mm, 108 * mm] if c["timeline"] else [170 * mm])]
    if c["evidence"]:
        out += [p("Evidence register", h2), table([[e["key"], p(when(e["ts"]), small), e["title"]] for e in c["evidence"]],
                                                  [12 * mm, 38 * mm, 120 * mm])]
    if inv:
        out += [Spacer(1, 8), p(f"{inv['ref']}. Analysis: {inv['engine'].get('label', 'unknown')}. "
                                f"Findings are hypotheses until verified on site.", small)]

    def footer(canvas, doc):
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(soft)
        canvas.drawString(20 * mm, 11 * mm, f"{product}  |  {r.ref}")
        canvas.drawRightString(190 * mm, 11 * mm, f"Page {doc.page}")

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                      title=f"{r.ref} {inc['title']}", author=org.name).build(out, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
