"""Three short manuals for the simulated equipment. Written for the demonstration; no real maker or product is described."""
from __future__ import annotations

import io

NOTE = "Demonstration manual. Written for simulated equipment. Do not use it for real machines."

# (title, devices, chapters); a chapter is (heading, [sections]); a section is (heading, [paragraphs or table rows])
PUMP = ("Cooling water pump: operation and maintenance (demo)", ("P-117", "P-118"), [
    ("1 Safety", [
        ("1.1 Before any work", ["Stop the pump, isolate and lock out the electrical supply, and prove it dead. Close the suction and discharge valves and release the pressure in the casing before opening it.",
                                 "The casing and pipework can stay hot after a long run at low flow. Let them cool below 40 °C."]),
        ("1.2 Intended use", ["The pump moves clean, treated cooling water between 5 °C and 60 °C. It is not suitable for liquids that carry solids larger than 2 mm."])]),
    ("2 Technical data", [
        ("2.1 Operating limits", ["Rated flow: 125 m³/h at 5.1 bar.", "Lowest continuous flow: 75 m³/h. Below this the liquid in the casing heats up and the bearings carry extra load.",
                                  "Normal vibration at the bearing housing: up to 2.8 mm/s. Advisory level: 4.5 mm/s. Stop level: 7.1 mm/s.", "Normal motor current: 20 to 24 A."]),
        ("2.2 Suction conditions", ["The pressure at the pump inlet must stay at least 0.5 bar above the vapour pressure of the water. A long, narrow or partly blocked suction line lowers this margin."])]),
    ("3 Starting and stopping", [
        ("3.1 First start", ["Open the suction valve fully. Fill the casing and vent the air at the top plug until water flows without bubbles. Never run the pump dry, not even to check its direction of rotation."]),
        ("3.2 Changing over to the standby pump", ["Start the standby pump against a closed discharge valve. Open its valve slowly while closing the valve of the running pump. Watch the common header pressure, which should not fall by more than 0.4 bar."])]),
    ("4 Alarms and troubleshooting", [
        ("4.1 Alarm STRAINER_DP_HIGH", ["The pressure drop across the suction strainer is above 0.3 bar. The strainer is filling with scale or debris.",
                                        "What to do: change over to the standby strainer within one shift. Do not wait for flow to fall. Clean the blocked basket as described in section 5.2."]),
        ("4.2 Alarm CAVITATION", ["Vapour bubbles are forming and collapsing at the impeller inlet. It sounds like gravel in the casing. Flow and discharge pressure fall together while vibration rises.",
                                  "Check in this order: 1. The suction strainer for blockage. 2. The suction valve, which must be fully open. 3. The level in the supply tank, at least 1.2 m above the suction pipe. 4. The suction line for air leaks at flanges and glands.",
                                  "Do not keep the pump running with this alarm. Ten minutes of cavitation can pit the impeller and damage the mechanical seal."]),
        ("4.3 Low flow with high discharge pressure", ["If flow falls while discharge pressure rises, the restriction is after the pump. Look for a closed or partly closed discharge valve, a stuck check valve or a blocked heat exchanger."])]),
    ("5 Maintenance", [
        ("5.1 Schedule", ["Every week: read the strainer pressure drop and listen for unusual noise.", "Every 3 months: measure vibration at both bearings and compare it with the first reading.", "Every 12 months: replace the bearing grease and check the coupling alignment."]),
        ("5.2 Cleaning the suction strainer", ["Isolate and drain the strainer. Lift out the basket and rinse it from the outside in. Remove scale with a 5% citric acid bath for 30 minutes, then rinse again. Replace the cover gasket each time.",
                                               "After refitting, vent the housing before opening it to the pump. Trapped air reaches the impeller and gives the same signs as cavitation."]),
        ("5.3 Mechanical seal", ["A leak of more than 10 drops a minute means the seal faces are worn. Replace the seal as a set. Dry running for even a few seconds can crack the faces."])]),
])
MOTOR = ("Conveyor drive motor: operation and maintenance (demo)", ("M-204", "M-205"), [
    ("1 Safety", [("1.1 Before any work", ["Isolate and lock out the motor supply and the conveyor controls. Wait until the shaft has stopped and prove the terminals dead.", "The frame can reach 80 °C in normal use. Let it cool before touching it."])]),
    ("2 Technical data", [("2.1 Ratings", ["Rated power: 22 kW. Rated speed: 1,480 rpm. Rated current: 43 A.", "Winding temperature in normal use: 55 to 68 °C. Warning level: 78 °C. The protection relay trips at 85 °C.",
                                           "Vibration in normal use: up to 2.8 mm/s. Advisory level: 4.5 mm/s."])]),
    ("3 Operation", [("3.1 Starts per hour", ["No more than six starts an hour from cold, or three when warm. Each start heats the winding as much as several minutes of full load."])]),
    ("4 Alarms and troubleshooting", [
        ("4.1 Alarm VIB_ADVISORY", ["Vibration at a bearing is above the advisory level. The usual reasons are a worn bearing, a coupling out of line or a loose foot bolt.",
                                    "Plan an inspection within 24 hours. If motor current is rising as well, stop at the next safe moment: the bearing is probably starting to seize."]),
        ("4.2 Alarm THERMAL_TRIP", ["The winding reached 85 °C and the protection relay stopped the drive. Do not reset the relay until the reason is known.",
                                    "If the current was high before the trip, look for a mechanical load: turn the shaft by hand with the supply isolated, and check the drive-end bearing, the coupling and the conveyor for a jam.",
                                    "If the current was normal, look for lost cooling: check the fan, the fan cover and the cooling ribs for dust, and the air temperature around the motor.",
                                    "Let the winding cool below 60 °C before restarting. Allow at least 30 minutes."])]),
    ("5 Maintenance", [
        ("5.1 Drive-end bearing", ["Regrease every 4,000 running hours with 20 g of lithium complex grease. Too much grease overheats the bearing as surely as too little.",
                                   "Replace the bearing if it feels rough when turned by hand, or if vibration stays above 4.5 mm/s after alignment."]),
        ("5.2 Coupling alignment", ["Align the coupling to within 0.05 mm, cold. Check it again after the first 24 hours and after any bearing change."]),
        ("5.3 Cooling", ["Clean the fan cover and cooling ribs every month in dusty areas. A 2 mm layer of dust can raise the winding temperature by 10 °C."])]),
])
COMPRESSOR = ("Plant air compressor: operation and maintenance (demo)", ("C-301",), [
    ("1 Safety", [("1.1 Before any work", ["Stop the compressor, lock out the supply and close the outlet valve. Release all pressure from the oil separator before opening anything. Hot oil under pressure causes serious burns."])]),
    ("2 Technical data", [("2.1 Operating limits", ["Discharge pressure: 7.0 to 7.8 bar.", "Oil temperature in normal use: 68 to 82 °C. Warning level: 88 °C. Highest allowed: 95 °C.", "The oil cooler needs at least 60 l/min of cooling water below 32 °C."])]),
    ("3 Alarms and troubleshooting", [
        ("3.1 High oil temperature", ["A slow rise over minutes or hours nearly always means the oil cooler is losing capacity. A sudden rise points to low oil level or a stuck thermostatic valve.",
                                      "Check in this order: 1. Cooling water flow and temperature at the cooler. 2. Scale or dirt in the oil cooler. 3. The oil level in the sight glass. 4. The thermostatic valve.",
                                      "Reduce the load straight away. Oil above 95 °C breaks down and leaves varnish on the screws."]),
        ("3.2 No communication with the controller", ["If the display works but the network link is lost, check the RS-485 connector on the controller, the end resistors and the unit address. The compressor keeps running on its own settings.",
                                                      "If the display is dark as well, check the control fuse F2 and the supply to the control cabinet."])]),
    ("4 Maintenance", [
        ("4.1 Cleaning the oil cooler", ["Clean the water side every 6 months, or when the difference between oil and water temperature grows by more than 8 °C. Circulate descaling fluid for one hour, then flush with clean water."]),
        ("4.2 Oil and filters", ["Change the oil and oil filter every 4,000 running hours. Take an oil sample every 1,000 hours."])]),
])
ALL = (PUMP, MOTOR, COMPRESSOR)


def build(manual) -> bytes:
    """Each section on its own page, with bookmarks, the way larger manuals are laid out."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    title, _, chapters = manual
    body = ParagraphStyle("b", fontName="Helvetica", fontSize=11, leading=16, spaceAfter=9)
    h0 = ParagraphStyle("h0", parent=body, fontName="Helvetica-Bold", fontSize=24, leading=30, spaceAfter=14)
    h1 = ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=17, leading=22, spaceAfter=10)
    h2 = ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=12.5, leading=17, spaceBefore=8, spaceAfter=5)

    class Doc(SimpleDocTemplate):
        def afterFlowable(self, f):
            level = getattr(f, "level", None)
            if level is not None:
                key = f"h{self.page}-{f.getPlainText()}"
                self.canv.bookmarkPage(key)
                self.canv.addOutlineEntry(f.getPlainText(), key, level)

    def heading(text, style, level):
        p = Paragraph(text, style)
        p.level = level
        return p

    # Contents come first, so page numbers are worked out from the layout: one page per section.
    lines, n = [], 3
    for chapter, sections in chapters:
        for name, _ in sections:
            lines.append(f"{name} {'.' * max(4, 90 - len(name) * 2)} {n}")
            n += 1
    out = [Spacer(1, 60 * mm), Paragraph(title, h0), Paragraph(NOTE, body), PageBreak(), Paragraph("Contents", h1), *[Paragraph(x, body) for x in lines], PageBreak()]
    for chapter, sections in chapters:
        for i, (name, paragraphs) in enumerate(sections):
            if i == 0:
                out.append(heading(chapter, h1, 0))
            out += [heading(name, h2, 1), *[Paragraph(p, body) for p in paragraphs], PageBreak()]

    def footer(canvas, doc):
        canvas.setFont("Helvetica", 8)
        canvas.drawString(20 * mm, 11 * mm, NOTE)
        canvas.drawRightString(190 * mm, 11 * mm, str(doc.page))
    buf = io.BytesIO()
    Doc(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm, title=title, invariant=1).build(out[:-1], onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
