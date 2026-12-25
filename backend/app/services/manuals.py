"""Machine manuals: reading them, finding the right passage, and quoting it exactly.

Search is by words, not by a language model: the same question always finds the same page, nothing leaves the
server, and every quote is text copied from the page it names.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import threading
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import Device, Manual, ManualPage

MAX_BYTES = 50 * 1024 * 1024
QUOTE_CHARS = 600
MAX_QUOTES = 4          # per investigation
MIN_COVERAGE = 0.35     # share of the question's weight a passage must answer before a report may quote it
_slots = threading.BoundedSemaphore(3)


class ManualError(Exception):
    """The reason, in words for the person who uploaded the file."""


# ---------------------------------------------------------------- reading PDFs
def _tool(args: list[str], data: bytes, timeout: float) -> bytes:
    with _slots:
        try:
            r = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("pdftool.py")), *args], input=data, env={},
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ManualError("This PDF took too long to read. Split it into smaller parts.") from exc
    if r.returncode == 3:
        raise ManualError(json.loads(r.stdout)["error"])
    if r.returncode:
        raise ManualError("This PDF could not be read. It may be damaged or too complex.")
    return r.stdout


def render_page(data: bytes, page: int, mark: str = "") -> bytes:
    return _tool(["render", str(page)], json.dumps(mark).encode() + b"\n" + data, 25)


def add(s: Session, org_id: str, title: str, filename: str, data: bytes, device_ids: list[str], by: str) -> Manual:
    digest = hashlib.sha256(data).hexdigest()
    same = s.scalar(select(Manual).where(Manual.org_id == org_id, Manual.sha256 == digest))
    if same:
        raise ManualError(f"This file is already here as “{same.title}”.")
    pages = json.loads(_tool(["extract"], data, 120))["pages"]
    m = Manual(org_id=org_id, title=title, filename=filename, sha256=digest, size=len(data), page_count=len(pages),
               empty_pages=sum(1 for p in pages if len(p["text"].strip()) < 20), device_ids=device_ids, uploaded_by=by, data=data)
    s.add(m)
    s.flush()
    section = ""
    for n, p in enumerate(pages, 1):
        words = [] if is_contents(p["text"]) else tokens(p["text"])
        s.add(ManualPage(org_id=org_id, manual_id=m.id, page=n, label=p["label"], section=section, headings=p["headings"], text=p["text"],
                         terms=f" {' '.join(words)} ", length=len(words)))
        section = p["headings"][-1] if p["headings"] else section
    s.flush()
    return m


def is_contents(text: str) -> bool:
    """A table of contents or index names everything and explains nothing, so it is never an answer."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if len(lines) < 5:
        return False
    leaders = sum(bool(re.search(r"(\.\s?){4,}\s*[\divx-]+$", x)) for x in lines)
    numbered = sum(bool(re.search(r"\s[\divx-]+$", x)) for x in lines)
    titled = any(re.fullmatch(r"(table of )?contents|index", x, re.I) for x in lines[:4])
    return leaders >= len(lines) * 0.4 or (titled and numbered >= len(lines) * 0.4)


# ---------------------------------------------------------------- words
_WORD = re.compile(r"(?:[^\W_]|[\u0900-\u0d7f])+(?:[-_/.](?:[^\W_]|[\u0900-\u0d7f])+)*")  # Indian scripts use marks that are not "letters"
STOP = set("""a an the and or but if then than of to in on at by for from with without into onto over under is are was were be been being
it its this that these those as not no do does did done can could may might must shall should will would has have had he she they we you
your our their there here when where which who whom what why how all any each every some such only own same so too very also between
during before after above below up down out off again more most other per via please tell me about find show happen happened""".split())
_ENDINGS = ("ations", "ation", "ating", "ates", "ated", "ate", "ages", "age", "ings", "ing", "ed", "es", "s", "e")


def stem(w: str) -> str:
    if len(w) < 4 or any(c.isdigit() for c in w):
        return w
    if w.endswith("ies") and len(w) > 5:
        return w[:-3] + "y"
    for e in _ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= (3 if e == "s" else 4):
            if e == "s" and w.endswith("ss"):
                return w
            w = w[:-len(e)]
            break
    return w[:-1] if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "sl" else w


def _forms(word: str) -> list[str]:
    """THERMAL_TRIP is searchable as the whole code and as its two words."""
    parts = [p for p in re.split(r"[-_/.]", word) if p]
    out = [stem(p) for p in parts if p not in STOP and (len(p) > 1 or p.isdigit())]
    return out if len(parts) == 1 else [*out, "".join(parts)]


def tokens(text: str) -> list[str]:
    return [t for w in _WORD.findall(unicodedata.normalize("NFKC", text).lower()) for t in _forms(w)]


# ---------------------------------------------------------------- finding a passage
def _units(text: str) -> list[str]:
    """Sentences, headings and table rows, in order. Joining neighbours gives back the page's own words."""
    out: list[str] = []
    open_ = False
    for line in text.splitlines():
        line = " ".join(line.split())
        if not line:
            open_ = False
            continue
        if open_ and not re.match(r"[•▪●◦*–-]\s|\(?\d{1,2}[.)]\s|\d+(\.\d+)+\s", line):
            out[-1] += " " + line
        else:
            out.append(line)
        # A short line with no full stop is a heading or a table row, unless the next one plainly continues it.
        open_ = not re.search(r"[.!?:]$", line) and len(line) >= 55
    return [u for x in out for u in re.split(r"(?<!\s\d[.)])(?<=[.!?])\s+(?=[^\W_a-z])", x) if u]


def best_passage(text: str, weight: dict[str, float]) -> tuple[str, set[str], bool]:
    """The quote, the question words in it, and whether the page has more to say after it."""
    units = _units(text)
    found = [{t for t in tokens(u) if t in weight} for u in units]
    best, span = 0.0, (0, 1)
    for i in range(len(units)):
        if not found[i]:
            continue
        seen: set[str] = set()
        size = 0
        for j in range(i, min(i + 5, len(units))):
            size += len(units[j]) + 1
            if size > QUOTE_CHARS and j > i:
                break
            seen |= found[j]
            value = sum(weight[t] for t in seen) - 0.12 * (j - i)
            if value > best + 1e-9:
                best, span = value, (i, j + 1)
    a, b = span
    matched = set().union(*found[a:b]) if units else set()
    # What to do usually follows what is wrong, so carry on to a sensible length.
    while b < len(units) and len(" ".join(units[a:b + 1])) <= QUOTE_CHARS and not re.match(r"\d+(\.\d+)*\s+[A-Z]", units[b]):
        b += 1
    quote = " ".join(units[a:b])
    more = b < len(units) - 1 and not re.match(r"\d+(\.\d+)*\s+[A-Z]", units[b])  # the very last line is usually a footer
    if len(quote) > QUOTE_CHARS:
        first = min((m.start() for m in _WORD.finditer(quote) if set(_forms(unicodedata.normalize("NFKC", m[0]).lower())) & matched), default=0)
        start = quote.rfind(" ", 0, max(0, first - 80)) + 1 if first > 80 else 0
        end = quote.rfind(" ", start, start + QUOTE_CHARS)
        cut = quote[start:end if end > start else start + QUOTE_CHARS]
        matched = {t for t in tokens(cut) if t in weight}
        quote, more = cut, True
    return quote, matched, more


@dataclass
class Hit:
    manual_id: str
    title: str
    page: int
    label: str
    section: str
    quote: str
    words: list[str]    # the words in the quote that matched, for highlighting
    more: bool          # the page continues after the quote
    coverage: float
    matched: set[str]
    score: float

    def public(self) -> dict:
        return {k: getattr(self, k) for k in ("manual_id", "title", "page", "label", "section", "quote", "words", "more")}


def for_device(s: Session, org_id: str, device_id: str) -> list[Manual]:
    return [m for m in s.scalars(select(Manual).where(Manual.org_id == org_id).order_by(Manual.title)) if device_id in m.device_ids]


def search(s: Session, org_id: str, query: str, manual_ids: list[str] | None = None, limit: int = 10) -> list[Hit]:
    terms = list(dict.fromkeys(tokens(query)))[:40]
    where = [ManualPage.org_id == org_id] + ([ManualPage.manual_id.in_(manual_ids)] if manual_ids is not None else [])
    if not terms or manual_ids == []:
        return []
    total, average = s.execute(select(func.count(), func.avg(ManualPage.length)).where(*where)).one()
    rows = s.execute(select(ManualPage.id, ManualPage.terms, ManualPage.length).where(
        *where, or_(*[ManualPage.terms.like(f"% {t} %") for t in terms]))).all()
    if not rows:
        return []
    counts = {r.id: Counter(r.terms.split()) for r in rows}
    seen_on = {t: sum(1 for c in counts.values() if t in c) for t in terms}
    weight = {t: math.log(1 + (total - n + 0.5) / (n + 0.5)) for t, n in seen_on.items()}
    # BM25: rare words count for more, repeats count for less each time, long pages get no advantage.
    def rank(r):
        c = counts[r.id]
        norm = 1.2 * (0.25 + 0.75 * r.length / max(1.0, float(average or 1)))
        return sum(weight[t] * c[t] * 2.2 / (c[t] + norm) for t in terms if t in c)
    top = sorted(((rank(r), r.id) for r in rows), key=lambda x: (-x[0], x[1]))[:max(25, limit * 2)]
    pages = {p.id: p for p in s.scalars(select(ManualPage).where(ManualPage.id.in_([i for _, i in top])))}
    titles = dict(s.execute(select(Manual.id, Manual.title).where(Manual.org_id == org_id)).all())
    whole = sum(weight.values())
    hits = []
    for score, pid in top:
        p = pages[pid]
        quote, matched, more = best_passage(p.text, weight)
        if not matched:
            continue
        coverage = sum(weight[t] for t in matched) / whole
        words = [w for w in dict.fromkeys(_WORD.findall(quote)) if set(_forms(unicodedata.normalize("NFKC", w).lower())) & matched]
        section = section_at(p, quote)
        about = sum(weight[t] for t in set(tokens(section)) & weight.keys()) / whole  # a section named after the question is likely the answer
        hits.append(Hit(p.manual_id, titles[p.manual_id], p.page, p.label, section, quote, words, more, coverage, matched, score * (0.4 + 0.6 * coverage + 0.5 * about)))
    return sorted(hits, key=lambda h: (-h.score, h.title, h.page))[:limit]


def section_at(p: ManualPage, quote: str) -> str:
    """The bookmark the quote falls under: the last one on this page that starts before it, else the one carried over."""
    flat = " ".join(p.text.split()).lower()
    at = flat.find(quote.lower()[:80])
    before = p.section
    for h in p.headings:
        pos = flat.find(" ".join(h.split()).lower())
        if pos <= max(at, 0) + len(quote) // 4 or at < 0:
            before = h
    return before


def page_name(page: int, label: str) -> str:
    """The number a PDF reader shows, plus the printed one when the file says it is different."""
    return f"page {page}" + (f" (printed {label})" if label and label != str(page) else "")


# ---------------------------------------------------------------- quotes for an investigation
def quotes_for(s: Session, device: Device, bundle: dict, candidates: list[dict], question: str = "") -> list[dict]:
    """Up to four passages from this device's own manuals, each with the reason it was looked up."""
    ids = [m.id for m in for_device(s, device.org_id, device.id)]
    if not ids:
        return []
    asks: list[tuple[str, str, str]] = []  # reason, words, exact code
    if question:
        asks.append(("Your question", question, ""))
    alarms = [i for i in bundle["items"] if i["kind"] == "event" and i["data"]["severity"] in ("warning", "error", "critical")
              and i["data"].get("type") != "platform"]
    rank = {"critical": 0, "error": 1, "warning": 2}
    for i in sorted(alarms, key=lambda i: rank[i["data"]["severity"]])[:4]:
        code = i["data"].get("code") or ""
        text = i["title"].removeprefix(f"{code}: ")
        asks.append((f"Alarm {code}" if code else f"Alarm “{text[:60]}”", f"{code} {text}", re.sub(r"[-_/.\s]", "", code).lower()))
    for c in candidates[:2]:
        asks.append((f"Possible cause: {c['pattern']['title'][0].lower()}{c['pattern']['title'][1:]}",
                     " ".join([c["pattern"]["title"], *[a for a, _ in c["pattern"]["verify"]]]), ""))
    found = []
    for reason, words, code in asks:
        good = [h for h in search(s, device.org_id, words, ids, 5)
                if (code and len(code) > 2 and code in {re.sub(r"[-_/.]", "", w).lower() for w in h.words})
                or (h.coverage >= MIN_COVERAGE and len(h.matched) >= 2)]
        found.append((reason, good))
    chosen: dict[tuple[str, int], dict] = {}
    for depth in range(2):  # everyone's best answer first, then second-best ones if there is room
        for reason, good in found:
            if depth < len(good):
                h = good[depth]
                at = (h.manual_id, h.page)
                if at in chosen:
                    if reason not in chosen[at]["reasons"]:
                        chosen[at]["reasons"].append(reason)
                elif len(chosen) < MAX_QUOTES and (depth == 0 or h.coverage >= 0.6):
                    chosen[at] = {**h.public(), "reasons": [reason]}
    return list(chosen.values())


def add_quotes(bundle: dict, device: Device, quotes: list[dict]) -> None:
    for q in quotes:
        where = f", {q['section']}" if q["section"] else ""
        bundle["items"].append({"key": f"E{len(bundle['items']) + 1}", "kind": "manual", "device_id": device.id, "ref_id": q["manual_id"], "ts": None,
                                "title": f"Manual “{q['title']}”, {page_name(q['page'], q['label'])}{where}", "data": q})
