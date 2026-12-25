"""Reads PDF files. Runs as its own short-lived process with no access to the application's settings,
because a PDF comes from outside and the library that parses it is native code.

    python -I pdftool.py extract            PDF on stdin, JSON on stdout
    python -I pdftool.py render PAGE        first line of stdin is JSON text to highlight, then the PDF; PNG on stdout
"""
import io
import json
import re
import sys

MAX_PAGES, MAX_CHARS, WIDTH_PX, MAX_HEIGHT_PX = 3000, 30_000, 1300, 2600


def fail(message):
    json.dump({"error": message}, sys.stdout)
    sys.exit(3)


def limits(cpu_s):
    try:
        import resource
    except ImportError:  # Windows has no such limits; the caller's timeout still applies
        return
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))


def open_pdf(data):
    import pypdfium2 as pdfium
    if b"%PDF-" not in data[:1024]:
        fail("This file is not a PDF.")
    try:
        doc = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        fail("This PDF is locked with a password. Save an unlocked copy and add that." if "password" in str(exc).lower()
             else "This PDF is damaged and cannot be opened.")
    if not len(doc):
        fail("This PDF has no pages.")
    return doc


def clean(text):
    text = re.sub(r"[\ufffe\u00ad\x02]\s*", "", text)  # words split over two lines are joined again
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff\uffff]", "", text)[:MAX_CHARS]


def extract(data):
    doc = open_pdf(data)
    if len(doc) > MAX_PAGES:
        fail(f"This PDF has {len(doc)} pages. The most allowed is {MAX_PAGES}; split it into parts.")
    headings = {}
    try:
        for n, mark in enumerate(doc.get_toc()):
            dest = mark.get_dest()
            at = dest.get_index() if dest else None
            if at is not None and n < 5000:
                headings.setdefault(at, []).append(clean(mark.get_title() or "").strip()[:160])
    except Exception:
        headings = {}
    pages = []
    for i in range(len(doc)):
        try:
            page = doc[i]
            tp = page.get_textpage()
            text = clean(tp.get_text_range())
            tp.close()
            page.close()
        except Exception:
            text = ""
        pages.append({"text": text, "label": clean(doc.get_page_label(i) or "")[:20], "headings": [h for h in headings.get(i, []) if h]})
    json.dump({"pages": pages}, sys.stdout)


def render(data, number, mark):
    import ctypes

    import pypdfium2.raw as raw
    from PIL import ImageDraw, ImageChops, Image
    doc = open_pdf(data)
    if not 1 <= number <= len(doc):
        fail("There is no such page.")
    page = doc[number - 1]
    w, h = page.get_size()
    if w <= 0 or h <= 0:
        fail("This page has no size.")
    image = page.render(scale=min(WIDTH_PX / w, MAX_HEIGHT_PX / h)).to_pil().convert("RGB")
    letters = lambda s: "".join(c for c in s.casefold() if c.isalnum())
    wanted = letters(mark)
    if wanted:
        tp = page.get_textpage()
        text, where = [], []
        for i in range(min(tp.count_chars(), MAX_CHARS)):
            for c in letters(chr(raw.FPDFText_GetUnicode(tp, i))):
                text.append(c)
                where.append(i)
        at = "".join(text).find(wanted)
        if at >= 0:
            rows = []
            x, y = ctypes.c_int(), ctypes.c_int()
            for i in dict.fromkeys(where[at:at + len(wanted)]):
                left, bottom, right, top = tp.get_charbox(i, loose=True)
                xs, ys = [], []
                for px, py in ((left, bottom), (right, top)):
                    raw.FPDF_PageToDevice(page, 0, 0, image.width, image.height, 0, px, py, x, y)
                    xs.append(x.value)
                    ys.append(y.value)
                box = [min(xs), min(ys), max(xs), max(ys)]
                r = rows[-1] if rows else None
                if r and abs(r[1] - box[1]) < 6 and -4 < box[0] - r[2] < 40:
                    r[0], r[1], r[2], r[3] = min(r[0], box[0]), min(r[1], box[1]), max(r[2], box[2]), max(r[3], box[3])
                else:
                    rows.append(box)
            layer = Image.new("RGB", image.size, "white")
            draw = ImageDraw.Draw(layer)
            for a, b, c, d in rows:
                draw.rectangle((a - 2, b - 1, c + 2, d + 1), fill=(255, 226, 110))
            image = ImageChops.multiply(image, layer)
    out = io.BytesIO()
    image.save(out, "PNG")
    sys.stdout.buffer.write(out.getvalue())


if __name__ == "__main__":
    if sys.argv[1] == "extract":
        limits(100)
        extract(sys.stdin.buffer.read())
    else:
        limits(20)
        first = sys.stdin.buffer.readline()
        render(sys.stdin.buffer.read(), int(sys.argv[2]), json.loads(first))
