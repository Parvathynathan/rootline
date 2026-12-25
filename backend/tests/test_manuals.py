import io
import json

import pytest
from sqlalchemy import func, select

from app import demo_manuals
from app.ai.investigator import run_investigation, validate
from app.ai.schema import Findings
from app.db import session_scope
from app.models import Investigation, InvestigationEvidence, Manual, ManualPage, Report
from app.services import manuals, reports


def pdf(*pages, outline=(), password=None):
    from reportlab.pdfgen.canvas import Canvas
    buf = io.BytesIO()
    c = Canvas(buf, encrypt=password)
    for n, lines in enumerate(pages):
        for title in [t for p, t in outline if p == n]:
            c.bookmarkPage(title)
            c.addOutlineEntry(title, title, 0)
        for i, line in enumerate(lines):
            c.drawString(60, 780 - 16 * i, line)
        c.showPage()
    c.save()
    return buf.getvalue()


BOOK = pdf(["Test motor manual"],
           ["Contents", "Thermal trip ............ 3", "Bearings ............ 4", "Thermal trip reset ............ 3", "Vibration ............ 4"],
           ["4.2 Alarm THERMAL_TRIP", "The winding reached the trip limit and the relay stopped the drive.", "Check the fan and the bearing before you reset the relay."],
           ["5.1 Bearings", "Replace the drive-end bearing when vibration stays above 4.5 mm/s."],
           outline=[(2, "4.2 Alarm THERMAL_TRIP"), (3, "5.1 Bearings")])


def upload(c, data=BOOK, title="Motor book", **params):
    return c.post("/api/manuals", params={"title": title, "filename": "book.pdf", **params}, content=data)


def investigate(w):
    with session_scope() as s:
        inv = s.scalar(select(Investigation).where(Investigation.org_id == w.org))
        iid = inv.id
    run_investigation(iid)
    with session_scope() as s:
        inv = s.get(Investigation, iid)
        ev = s.scalars(select(InvestigationEvidence).where(InvestigationEvidence.investigation_id == iid)).all()
        rep = s.scalar(select(Report).where(Report.investigation_id == iid))
        s.expunge_all()
        return inv, ev, rep


def test_a_report_quotes_the_exact_page(world, now):
    c = world.client()
    r = upload(c, device_id=world.dev)
    assert r.status_code == 201 and r.json()["pages"] == 4 and r.json()["devices"][0]["external_id"] == "M-1"
    world.trip(now)
    inv, ev, rep = investigate(world)
    first = rep.content["manual"][0]
    assert (first["page"], first["section"]) == (3, "4.2 Alarm THERMAL_TRIP") and "Alarm THERMAL_TRIP" in first["reasons"]
    assert "Check the fan and the bearing before you reset the relay." in first["quote"]
    assert {m["page"] for m in rep.content["manual"]} <= {3, 4}  # never the table of contents
    assert next(e for e in ev if e.key == first["key"]).title == "Manual “Motor book”, page 3, 4.2 Alarm THERMAL_TRIP"
    full = c.get(f"/api/reports/{rep.id}").json()["content"]["manual"]
    assert full == rep.content["manual"]
    from app.models import Organization
    with session_scope() as s:
        out = reports.render_pdf(s.get(Report, rep.id), s.get(Organization, world.org), "X")
    text = " ".join(p["text"] for p in json.loads(manuals._tool(["extract"], out, 30))["pages"])
    assert "What the manual says" in text and "Motor book, page 3" in text
    # Deleting the manual leaves the report as it was.
    assert c.delete(f"/api/manuals/{r.json()['id']}").status_code == 204
    assert c.get(f"/api/reports/{rep.id}").json()["content"]["manual"] == full
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(ManualPage).where(ManualPage.org_id == world.org)) == 0


def test_only_this_devices_own_relevant_manuals_are_quoted(world, now):
    c = world.client()
    upload(c)  # not linked to the device
    upload(c, pdf(["Canteen menu", "Soup, bread and coffee are served from noon."], ["Parking", "Leave the fire lane clear at all times."]), "Canteen", device_id=world.dev)
    world.trip(now)
    _, ev, rep = investigate(world)
    assert rep.content["manual"] == [] and not [e for e in ev if e.kind == "manual"]


def test_a_manual_cannot_stand_in_for_a_recorded_fact():
    items = [{"key": "E1", "kind": "event", "title": "Trip", "ts": None, "data": {}}, {"key": "E2", "kind": "manual", "title": "Page 3", "ts": None, "data": {"quote": "Fans fail."}}]
    claim = lambda *k: {"statement": "The fan failed.", "evidence": list(k)}
    cause = lambda *c: {"title": "Fan", "explanation": "", "confidence": "low", "supporting": list(c), "contradicting": []}
    f, removed = validate(Findings.model_validate({"conclusion": "probable_cause", "summary": "", "immediate_explanation": claim("E2"), "observed_facts": [claim("E2"), claim("E1", "E2")],
                                                   "causes": [cause(claim("E2")), cause(claim("E1"), claim("E2"))], "unknowns": [], "actions": []}), items)
    assert len(f.observed_facts) == 1 and f.immediate_explanation is None and len(f.causes) == 1 and len(f.causes[0].supporting) == 2
    assert any("Only a manual says this" in r for r in removed)


def test_search_finds_codes_and_word_forms_and_quotes_the_page_exactly(world):
    c = world.client("viewer")
    mid = upload(world.client()).json()["id"]
    find = lambda q, **p: c.get("/api/manuals/search", params={"q": q, **p}).json()
    for q in ("THERMAL_TRIP", "thermal trip", "how do I reset the relays?", "alarm thermal-trip"):
        assert find(q)[0]["page"] == 3, q
    hit = find("replacing bearings")[0]
    assert hit["page"] == 4 and "bearing" in hit["words"]
    assert hit["quote"] in " ".join(c.get(f"/api/manuals/{mid}/pages/4").json()["text"].split())
    assert find("zebra") == [] and find("%%") == [] and find("the of") == []
    assert find("bearing", device_id=world.dev) == []  # not linked to it


def test_words():
    t = manuals.tokens
    assert t("Bearings") == t("bearing") and t("cavitating") == t("cavitation") and t("blocked") == t("blockage") and t("batteries") == t("battery")
    assert t("E-47") == ["47", "e47"] and "thermaltrip" in t("THERMAL_TRIP") and t("ﬁlter") == t("filter") and t("तापमान बहुत") == ["तापमान", "बहुत"]
    assert not manuals.is_contents("Limits\n1 40\n2 50\n3 60\n4 70\n5 80")  # a table of numbers is not an index


def test_the_page_picture_shows_the_quote(world):
    c = world.client()
    mid = upload(c).json()["id"]
    plain = c.get(f"/api/manuals/{mid}/pages/3/image")
    marked = c.get(f"/api/manuals/{mid}/pages/3/image", params={"mark": "The winding reached the trip limit and the relay stopped the drive. Check the fan"})
    assert plain.status_code == marked.status_code == 200 and plain.headers["content-type"] == "image/png"
    from PIL import Image
    yellow = lambda r: sum(n for n, p in Image.open(io.BytesIO(r.content)).convert("RGB").getcolors(1 << 24) if p == (255, 226, 110))
    assert yellow(plain) == 0 and yellow(marked) > 3000
    assert c.get(f"/api/manuals/{mid}/pages/5/image").status_code == 404 and c.get(f"/api/manuals/{mid}/pages/0").status_code == 404
    got = c.get(f"/api/manuals/{mid}/file")
    assert got.content == BOOK and "attachment" in got.headers["content-disposition"]


@pytest.mark.parametrize("data,says", [(b"hello", "not a PDF"), (b"", "not a PDF"), (b"%PDF-1.7 broken", "damaged"), (pdf(["x"], password="secret"), "password")])
def test_bad_files_are_refused_with_a_reason(world, data, says):
    r = upload(world.client(), data)
    assert r.status_code == 422 and says in r.json()["detail"]


def test_large_duplicate_and_scanned_files(world, monkeypatch):
    c = world.client()
    r = upload(c, pdf([], []), "Scan")
    assert r.status_code == 201 and r.json()["empty_pages"] == r.json()["pages"] == 2
    upload(c)
    assert "already here as “Motor book”" in upload(c, title="Again").json()["detail"]
    monkeypatch.setattr(manuals, "MAX_BYTES", 100)
    assert upload(c, title="Big").status_code == 413


def test_access(world, now):
    mid = upload(world.client("engineer")).json()["id"]
    for role in ("viewer", "operator"):
        c = world.client(role)
        assert c.get("/api/manuals").json()[0]["title"] == "Motor book" and "data" not in c.get(f"/api/manuals/{mid}").json()
        assert upload(c).status_code == c.delete(f"/api/manuals/{mid}").status_code == c.put(f"/api/manuals/{mid}", json={"title": "x"}).status_code == 403
    other = type(world)().client()
    for path in ("", "/pages/3", "/pages/3/image", "/file"):
        assert other.get(f"/api/manuals/{mid}{path}").status_code == 404
    assert other.get("/api/manuals").json() == other.get("/api/manuals/search", params={"q": "bearing"}).json() == []
    assert upload(other, device_id=world.dev).status_code == 404
    assert upload(other).status_code == 201  # the same file is fine in another organization
    assert any(a["action"] == "manual.added" for a in world.client().get("/api/audit").json()["items"])


def test_demo_manuals_say_what_they_are():
    for m in demo_manuals.ALL:
        pages = json.loads(manuals._tool(["extract"], demo_manuals.build(m), 30))["pages"]
        assert all("Demonstration manual" in p["text"] for p in pages) and "(demo)" in m[0]
        for line in pages[1]["text"].splitlines():  # the printed contents must name the right page
            if "...." in line:
                name, page = line.split(" ....")[0].strip(), int(line.split()[-1])
                assert name in pages[page - 1]["text"], line
