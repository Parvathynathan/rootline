"""Creates workspaces.

    python -m app.seed demo                  the demonstration workspace, fed by the simulator
    python -m app.seed admin EMAIL "ORG"     an empty organisation with one admin (password read from the terminal)

The demonstration history is not hand-written. Past scenarios are replayed through the same
ingest, detection, investigation and reporting code the live system uses, with a simulated clock.
"""
from __future__ import annotations

import getpass
import json
import os
import sys
from datetime import datetime, timedelta

from sqlalchemy import insert, select, update

from simulator.model import NORMAL, SCENARIOS, value

from . import demo_manuals
from .ai.investigator import run_investigation
from .config import get_settings
from .connectors.base import RawEvent, Sample
from .db import session_scope, to_ms, utcnow
from .models import (Alert, DetectionRule, Device, Incident, IncidentActivity, Integration, Investigation, Membership,
                     Notification, NotificationRule, Organization, Report, Site, TelemetrySample, User)
from .security import hash_password, new_token, token_hash
from .services import incidents, manuals, notify
from .services.detection import run_detection, validate_params
from .services.ingest import ingest

DEMO_PASSWORD = "demo-operations-2026"
MOTOR = [("winding_temperature", "Winding temperature", "°C", "WindingTemperature", "temperature"), ("vibration", "Vibration", "mm/s", "Vibration", "vibration"),
         ("current", "Motor current", "A", "Current", "current"), ("speed", "Shaft speed", "rpm", "Speed", "speed"), ("running", "Running", "", "Running", "state")]
PUMP = [("flow", "Flow", "m³/h", "flow"), ("discharge_pressure", "Discharge pressure", "bar", "pressure"), ("vibration", "Vibration", "mm/s", "vibration"),
        ("current", "Motor current", "A", "current")]
APP = [("latency_p95", "Latency p95", "ms", "/latency/p95_ms", "latency"), ("error_rate", "Error rate", "%", "/errors/percent", "error_rate"),
       ("memory", "Memory used", "MB", "/memory/used_mb", "memory"), ("requests", "Requests", "req/s", "/requests/per_second", None)]


def _m(metric, label, unit, source, role=None):
    out = {"metric": metric, "label": label, "unit": unit, "source": source}
    return {**out, "role": role} if role else out


def early_warnings(org_id: str) -> list[DetectionRule]:
    def r(name, device_type, metric, op, limit, window=600, horizon=3600):
        return DetectionRule(org_id=org_id, name=name, kind="forecast", severity="warning", device_type=device_type, cooldown_s=600,
                             params=validate_params("forecast", {"metric": metric, "op": op, "value": limit, "window_s": window, "horizon_s": horizon}))
    return [r("Winding temperature heading for its limit", "motor", "winding_temperature", ">", 78),
            r("Motor vibration heading for its limit", "motor", "vibration", ">", 5),
            r("Pump flow heading for its minimum", "pump", "flow", "<", 75),
            r("Compressor oil temperature heading for its limit", "compressor", "oil_temperature", ">", 95),
            r("Host disk filling up", "host", "disk", ">", 92, 21600, 86400)]


def early_warning_notice(org_id: str) -> NotificationRule:
    return NotificationRule(org_id=org_id, name="Early warnings", triggers=["early_warning"], min_severity="warning",
                            roles=["operator", "engineer", "admin"], channel_ids=[], escalate_roles=[], escalate_channel_ids=[])


def default_rules(org_id: str) -> list[DetectionRule]:
    def r(name, kind, severity, params, device_type=None, opens=False, title="", cooldown=60):
        return DetectionRule(org_id=org_id, name=name, kind=kind, severity=severity, params=validate_params(kind, params),
                             device_type=device_type, opens_incident=opens, incident_title=title, cooldown_s=cooldown)
    return [
        r("Protective trip", "alarm_pattern", "critical", {"codes": ["*_TRIP", "EMERGENCY_STOP"]}, "motor", True, "{device} stopped on a protective trip"),
        r("Winding temperature high", "threshold", "warning", {"metric": "winding_temperature", "op": ">", "value": 78, "clear_value": 74, "duration_s": 5}, "motor"),
        r("Motor vibration high", "threshold", "warning", {"metric": "vibration", "op": ">", "value": 5, "clear_value": 4, "duration_s": 5}, "motor"),
        r("Pump cavitation alarm", "alarm_pattern", "critical", {"codes": ["CAVITATION"]}, "pump", True, "{device} is cavitating"),
        r("Pump flow low", "threshold", "high", {"metric": "flow", "op": "<", "value": 75, "clear_value": 85, "duration_s": 8}, "pump", True, "{device} flow is below its minimum"),
        r("Compressor oil temperature high", "threshold", "high", {"metric": "oil_temperature", "op": ">", "value": 95, "clear_value": 90, "duration_s": 20}, "compressor", True),
        r("Process killed: out of memory", "alarm_pattern", "critical", {"codes": ["OOM_KILLED"]}, "application", True, "{device} ran out of memory"),
        r("Repeated application errors", "repeated_error", "high", {"count": 5, "window_s": 300, "min_severity": "error"}, "application", True, "{device} is returning repeated errors"),
        r("Latency above its baseline", "rate_of_change", "warning", {"metric": "latency_p95", "window_s": 20, "baseline_s": 600, "change_pct": 80, "min_change": 60, "direction": "up"}, "application"),
        r("Host disk nearly full", "threshold", "high", {"metric": "disk", "op": ">", "value": 92, "clear_value": 90, "duration_s": 60}, "host", True, "{device} disk is nearly full"),
        *early_warnings(org_id),
        r("Device stopped reporting", "heartbeat", "high", {}, None, True, "{device} stopped reporting"),
    ]


def _user(s, email, name, password):
    u = s.scalar(select(User).where(User.email == email))
    if not u:
        u = User(email=email, name=name, password_hash=hash_password(password))
        s.add(u)
        s.flush()
    return u


def _replay(org_id: str, sid: str, began: datetime, note: dict) -> None:
    """Run one scenario through the real pipeline as if the clock read `began`."""
    sc = SCENARIOS[sid]
    with session_scope() as s:
        dev = s.scalar(select(Device).where(Device.org_id == org_id, Device.external_id == sc.device))
        did, iid = dev.id, dev.integration_id
    active = {sid: began.timestamp()}
    step, fired = 5, set()
    end = int(sc.headline_at + 60)
    for t in range(-60, end + 1, step):
        now = began + timedelta(seconds=t)
        with session_scope() as s:
            samples = [Sample(did, m, to_ms(now), value(sc.device, m, now.timestamp(), active)) for m in NORMAL[sc.device]]
            events = []
            for i, e in enumerate(sc.events):
                if i not in fired and t >= e.at:
                    fired.add(i)
                    ts = began + timedelta(seconds=e.at)
                    events.append(RawEvent(did, ts, e.severity, e.type, e.code, e.message, {"ts": ts.isoformat(), "severity": e.severity, "code": e.code, "message": e.message}))
            ingest(s, s.get(Integration, iid), samples, events, [], now)
            s.flush()
            run_detection(s, now=now, org_id=org_id)
    closed = began + timedelta(seconds=end)
    with session_scope() as s:
        inv = s.scalar(select(Investigation).where(Investigation.device_id == did, Investigation.status == "queued"))
        inv_id, queued = inv.id, inv.not_before
        inv.window_end = closed
    run_investigation(inv_id)
    with session_scope() as s:
        # The replay ran in real time, so put the records it wrote back on the scenario's clock.
        inv = s.get(Investigation, inv_id)
        shift = queued - inv.started_at
        inv.steps = [{**x, "started_at": (datetime.fromisoformat(x["started_at"]) + shift).isoformat(),
                      "finished_at": (datetime.fromisoformat(x["finished_at"]) + shift).isoformat()} for x in inv.steps]
        inv.started_at, inv.finished_at = queued, inv.finished_at + shift
        inc = s.get(Incident, inv.incident_id)
        done = inv.finished_at
        for r in s.scalars(select(Report).where(Report.investigation_id == inv.id)):
            r.created_at = done
        for a in s.scalars(select(IncidentActivity).where(IncidentActivity.incident_id == inc.id, IncidentActivity.kind == "report")):
            a.ts = done
        from .models import Delivery
        for n in s.scalars(select(Notification).where(Notification.incident_id == inc.id, Notification.trigger == "report_ready")):
            n.created_at = done
            s.execute(update(Delivery).where(Delivery.notification_id == n.id).values(created_at=done, delivered_at=done))
        s.execute(update(Alert).where(Alert.device_id == did, Alert.state == "active").values(state="cleared", cleared_at=closed + timedelta(minutes=5)))
        person = s.scalar(select(User).where(User.email == note["by"]))
        ack, res = began + timedelta(minutes=note["ack_min"]), began + timedelta(minutes=note["resolve_min"])
        inc.status, inc.owner_id, inc.acknowledged_by, inc.acknowledged_at = "resolved", person.id, person.id, ack
        inc.resolved_at, inc.verification, inc.confirmed_cause, inc.resolution_note = res, "verified", note["cause"], note["note"]
        incidents.log(s, inc, "acknowledged", f"Acknowledged by {person.name}.", person.name, ts=ack)
        incidents.log(s, inc, "resolved", f"Resolved by {person.name}. Verified failure. Cause: {note['cause']}", person.name, ts=res)
        for trig, ts, title, body in (("incident_acknowledged", ack, f"{inc.ref} acknowledged", f"{person.name} acknowledged: {inc.title}"),
                                      ("incident_resolved", res, f"{inc.ref} resolved", note["note"])):
            notify.emit(s, org_id, trig, incident=inc, title=title, body=body, now=ts)
        s.execute(update(Delivery).where(Delivery.org_id == org_id).values(read_at=res))


def _backfill(org_id: str, start: datetime, end: datetime, skip: list[tuple[str, datetime, datetime]], step_s: int = 30) -> None:
    with session_scope() as s:
        for d in s.scalars(select(Device).where(Device.org_id == org_id)):
            if d.external_id not in NORMAL:
                continue
            rows, t = [], start
            while t < end:
                if not any(x == d.external_id and a <= t <= b for x, a, b in skip):
                    rows += [{"org_id": org_id, "device_id": d.id, "metric": m, "ts": to_ms(t), "value": value(d.external_id, m, t.timestamp())} for m in NORMAL[d.external_id]]
                t += timedelta(seconds=step_s)
            s.execute(insert(TelemetrySample), rows)
            d.last_seen_at = t - timedelta(seconds=step_s)
            d.last_values = {m: {"v": value(d.external_id, m, d.last_seen_at.timestamp()), "ts": to_ms(d.last_seen_at)} for m in NORMAL[d.external_id]}


def _demo_manuals(s, org: Organization) -> None:
    """Once per workspace, so a demonstration made before manuals existed gets them, and deleted ones stay deleted."""
    if org.settings.get("demo_manuals"):
        return
    ids = dict(s.execute(select(Device.external_id, Device.id).where(Device.org_id == org.id)).all())
    for manual in demo_manuals.ALL:
        try:
            manuals.add(s, org.id, manual[0], manual[0].split(":")[0].lower().replace(" ", "-") + "-demo.pdf", demo_manuals.build(manual),
                        [ids[x] for x in manual[1] if x in ids], "Demonstration")
        except manuals.ManualError as exc:
            print(f"Demo manual not added: {exc}")
    org.settings = {**org.settings, "demo_manuals": True}


def seed_demo(history_hours: float = 24) -> dict:
    host = {k: os.environ.get(f"SIM_{k.upper()}_HOST", os.environ.get("SIM_HOST", "127.0.0.1")) for k in ("opcua", "mqtt", "modbus", "http")}
    port = {k: int(os.environ.get(f"SIM_{k.upper()}_PORT", v)) for k, v in {"opcua": 4840, "mqtt": 1883, "modbus": 5020, "http": 9101}.items()}
    with session_scope() as s:
        if have := s.scalar(select(Organization).where(Organization.slug == "meridian-demo")):
            _demo_manuals(s, have)
            print("The demonstration workspace already exists.")
            return {}
        org = Organization(name="Meridian Process Works (demo)", slug="meridian-demo", is_demo=True, settings={})
        other = Organization(name="Northgate Water (demo)", slug="northgate-demo", is_demo=True, settings={})
        s.add_all([org, other])
        s.flush()
        people = {r: _user(s, f"{r}@demo.example.com", n, DEMO_PASSWORD) for r, n in
                  (("admin", "Asha Verma"), ("engineer", "Tomás Reyes"), ("operator", "Lena Fischer"), ("viewer", "Sam Okafor"))}
        for r, u in people.items():
            s.add(Membership(org_id=org.id, user_id=u.id, role=r))
        s.add(Membership(org_id=other.id, user_id=people["admin"].id, role="admin"))
        works = Site(org_id=org.id, name="Riverside Works", location="Building 2, packing and utilities", timezone="Asia/Kolkata")
        dc = Site(org_id=org.id, name="Harbour Data Room", location="Application hosting", timezone="Europe/London")
        s.add_all([works, dc, Site(org_id=other.id, name="Northgate Intake", timezone="Europe/London")])
        s.flush()

        def integ(name, ctype, config, poll=2.0, simulated=True):
            i = Integration(org_id=org.id, name=name, connector_type=ctype, config=config, poll_interval_s=poll, is_simulated=simulated)
            s.add(i)
            s.flush()
            return i
        plc = integ("Packing line PLC", "opcua", {"endpoint": f"opc.tcp://{host['opcua']}:{port['opcua']}", "username": "", "security": "", "event_type_node": "ns=2;i=1"})
        mqtt = integ("Cooling water gateway", "mqtt", {"host": host["mqtt"], "port": port["mqtt"], "tls": False, "username": "", "client_id": "", "discovery_topic": "plant/#"})
        mod = integ("Compressor room Modbus", "modbus", {"host": host["modbus"], "port": port["modbus"], "timeout_s": 2})
        web = integ("Business applications", "http", {"base_url": f"http://{host['http']}:{port['http']}", "auth_header": "", "discovery_path": "/orders/metrics.json", "timeout_s": 5})
        chill = integ("Chiller hall OPC UA", "opcua", {"endpoint": "opc.tcp://127.0.0.1:4899", "username": "", "security": "", "event_type_node": ""}, 5)
        agent = integ("Edge gateway EG-01", "agent", {"note": "Runs on the machine hosting this platform"}, 5, simulated=False)
        token = new_token("gw_")
        agent.token_hash = token_hash(token)

        def dev(ext, name, dtype, site, i, metrics, source=None, group="", crit="medium", impact="", meta=None, hb=30):
            s.add(Device(org_id=org.id, site_id=site.id, integration_id=i.id, external_id=ext, name=name, device_type=dtype, metrics=metrics,
                         source_config=source or {}, asset_group=group, criticality=crit, impact_note=impact, meta=meta or {}, heartbeat_timeout_s=hb))
        for ext, name, crit, impact in (("M-204", "Infeed conveyor motor", "critical", "Packing line 2 stops within a minute. Upstream filling must be paused by hand."),
                                        ("M-205", "Outfeed conveyor motor", "high", "Finished cases back up on the line within about ten minutes.")):
            dev(ext, name, "motor", works, plc, [_m(a, b, c, {"node_id": f"ns=2;s={ext}.{n}"}, r) for a, b, c, n, r in MOTOR], {"event_source": ext},
                "Packing line 2", crit, impact, {"Rated power": "22 kW", "Controller": "Line 2 PLC"})
        for ext, name, crit, impact in (("P-117", "Cooling water pump A", "critical", "Chilled loop flow falls. Compressor C-301 loses cooling if P-118 cannot carry the load."),
                                        ("P-118", "Cooling water pump B", "high", "No redundancy for pump A while this is down.")):
            dev(ext, name, "pump", works, mqtt, [_m(a, b, c, {"key": a}, r) for a, b, c, r in PUMP],
                {"telemetry_topic": f"plant/cooling/{ext.lower()}/telemetry", "events_topic": f"plant/cooling/{ext.lower()}/events"}, "Cooling water", crit, impact, {"Rated flow": "125 m³/h"})
        dev("C-301", "Plant air compressor", "compressor", works, mod, [
            _m("discharge_pressure", "Discharge pressure", "bar", {"address": 0, "kind": "input", "type": "uint16", "scale": 0.01}, "pressure"),
            _m("oil_temperature", "Oil temperature", "°C", {"address": 1, "kind": "input", "type": "uint16", "scale": 0.1}, "temperature"),
            _m("load", "Load", "%", {"address": 2, "kind": "input", "type": "uint16", "scale": 0.1}, "load")], {"unit_id": 1}, "Plant air", "high", "Pneumatic actuators on lines 1 and 2 lose pressure.")
        for ext, name, path, crit, impact in (("APP-ORDERS", "Order service", "orders", "critical", "New orders are rejected while the service is down."),
                                              ("APP-BILLING", "Billing service", "billing", "high", "Invoices are delayed. Orders are not affected.")):
            dev(ext, name, "application", dc, web, [_m(a, b, c, {"pointer": p}, r) for a, b, c, p, r in APP], {"path": f"/{path}/metrics.json", "events_path": f"/{path}/logs.json"}, "Order processing", crit, impact)
        dev("CH-402", "Process chiller", "chiller", works, chill, [_m("supply_temperature", "Supply temperature", "°C", {"node_id": "ns=2;s=CH402.SupplyTemp"}, "temperature")], {}, "Chilled water", "medium", "Commissioning in progress.")
        dev("HOST-01", "Platform host", "host", dc, agent, [_m("cpu", "CPU used", "%", {}, "cpu"), _m("memory", "Memory used", "%", {}, "memory"),
                                                             _m("disk", "Disk used", "%", {}, "disk"), _m("load1", "Load average, 1 min", "", {}, "load")], {}, "Platform", "medium", "Monitoring itself is affected.", hb=60)
        s.add_all(default_rules(org.id))
        s.flush()
        _demo_manuals(s, org)
        beat = s.scalar(select(DetectionRule).where(DetectionRule.org_id == org.id, DetectionRule.kind == "heartbeat"))
        beat.enabled = False  # the replay clock would make idle devices look silent
        s.add_all([
            NotificationRule(org_id=org.id, name="Operations: high and critical", triggers=["incident_opened", "incident_severity_raised", "report_ready", "investigation_failed"],
                             min_severity="high", roles=["operator", "engineer", "admin"], channel_ids=[], escalate_after_min=15, escalate_roles=["admin"], escalate_channel_ids=[]),
            NotificationRule(org_id=org.id, name="Status changes", triggers=["incident_acknowledged", "incident_resolved"], min_severity="high", roles=["engineer", "admin"], channel_ids=[], escalate_roles=[], escalate_channel_ids=[]),
            early_warning_notice(org.id)])
        org_id, beat_id = org.id, beat.id

    now = utcnow().replace(microsecond=0)
    span = timedelta(hours=history_hours)
    old = now - timedelta(days=11, hours=3)
    pump_at, app_at = now - span * 0.76, now - span * 0.27
    skip = [("P-117", pump_at - timedelta(seconds=60), pump_at + timedelta(seconds=145)), ("APP-ORDERS", app_at - timedelta(seconds=60), app_at + timedelta(seconds=155))]
    _backfill(org_id, old - timedelta(minutes=40), old - timedelta(seconds=60), [])
    _replay(org_id, "motor-thermal-trip", old, dict(by="engineer@demo.example.com", ack_min=4, resolve_min=190, cause="Drive-end bearing worn; motor drawing excess current",
            note="Replaced drive-end bearing, checked alignment, returned to service. Vibration back to 2.1 mm/s."))
    _backfill(org_id, now - span, now, skip)
    # last_seen_at now points at the present; the replays below only ever move it forward.
    _replay(org_id, "pump-suction-loss", pump_at, dict(by="operator@demo.example.com", ack_min=3, resolve_min=52, cause="Suction strainer blocked with scale",
            note="Changed over to standby strainer and cleaned the blocked one. Flow back to 118 m³/h."))
    _replay(org_id, "app-memory-exhaustion", app_at, dict(by="engineer@demo.example.com", ack_min=2, resolve_min=88, cause="Unbounded cache in the order export job",
            note="Rolled back order-service to the previous release and limited the export cache."))
    with session_scope() as s:
        s.get(DetectionRule, beat_id).enabled = True
        s.get(Organization, org_id)
    data = get_settings().data_dir
    data.mkdir(parents=True, exist_ok=True)
    (data / "demo-gateway.token").write_text(token)
    os.chmod(data / "demo-gateway.token", 0o600)
    (data / "demo-gateway.json").write_text(json.dumps({
        "url": os.environ.get("GATEWAY_URL", "http://127.0.0.1:8000"), "token_file": str(data / "demo-gateway.token"), "buffer": str(data / "gateway-buffer.db"),
        "interval_s": 5, "host": {"device": "HOST-01", "disk_path": "/", "logs": []}}, indent=2))
    print(f"Demonstration workspace ready. Sign in as admin@demo.example.com, password {DEMO_PASSWORD}")
    return {"org_id": org_id, "token": token}


def create_admin(email: str, org_name: str) -> None:
    password = os.environ.get("ROOTLINE_ADMIN_PASSWORD") or getpass.getpass("Password (12 characters or more): ")
    if len(password) < 12:
        sys.exit("The password must have at least 12 characters.")
    with session_scope() as s:
        slug = "".join(c if c.isalnum() else "-" for c in org_name.lower()).strip("-")[:50]
        org = Organization(name=org_name, slug=slug, settings={})
        s.add(org)
        s.flush()
        u = _user(s, email.lower(), email.split("@")[0], password)
        s.add_all([Membership(org_id=org.id, user_id=u.id, role="admin"), Site(org_id=org.id, name="Main site"), *default_rules(org.id), early_warning_notice(org.id),
                   NotificationRule(org_id=org.id, name="High and critical incidents", triggers=["incident_opened", "incident_severity_raised", "report_ready"],
                                    min_severity="high", roles=["operator", "engineer", "admin"], channel_ids=[], escalate_roles=[], escalate_channel_ids=[])])
    print(f"Created {org_name} with admin {email}.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["demo"]:
        seed_demo()
    elif sys.argv[1:2] == ["admin"] and len(sys.argv) == 4:
        create_admin(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)
