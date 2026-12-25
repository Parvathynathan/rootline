import math
from datetime import timedelta

from sqlalchemy import select

from app.db import session_scope
from app.models import Alert, DetectionRule, Device, Incident, Notification, NotificationRule
from app.workspace import early_warning_notice
from app.services.forecast import about, project
from simulator.model import value

LIMIT = 78  # winding temperature, from the default rules


def alerts(w, **by):
    with session_scope() as s:
        out = s.scalars(select(Alert).where(Alert.device_id == w.dev, Alert.kind == "forecast").order_by(Alert.detected_at)).all()
        s.expunge_all()
        return [a for a in out if all(getattr(a, k) == v for k, v in by.items())]


def run(w, start, seconds, temp, step=5, detect=True, extra=()):
    """Feeds temp(t) with a little ripple, checking for alerts every 15 s. Returns the time of the first early warning."""
    first = None
    for t in range(0, seconds, step):
        at = start + timedelta(seconds=t)
        w.feed(at, [("winding_temperature", temp(t) + (0.2 if t // step % 2 else -0.2)), *extra])
        if detect and t % 15 == 0:
            w.detect(at)
            if first is None and alerts(w):
                first = t
    return first


def test_warns_well_before_the_limit_with_a_fair_estimate_then_records_that_it_was_reached(world, now):
    with session_scope() as s:
        s.add(early_warning_notice(world.org))
    climb = lambda t: 60 + max(0, t - 300) * 0.02  # noqa: E731  reaches 78 °C at t = 1200
    first = run(world, now, 1170, climb)
    assert first and first < 600, f"warned at {first}"
    a, = alerts(world)
    assert a.state == "active" and a.incident_id is None and "78 °C" in a.summary and "rising 1.2 °C per minute" in a.summary
    assert abs(a.observed["eta_ms"] / 1000 - (now.timestamp() + 1200)) < 30
    with session_scope() as s:
        n, = s.scalars(select(Notification).where(Notification.org_id == world.org, Notification.trigger == "early_warning")).all()
        assert "M-1" in n.title and n.incident_id is None and n.link.startswith(f"/app/devices/{world.dev}")
    run(world, now + timedelta(seconds=1170), 90, lambda t: climb(1170 + t))
    a, = alerts(world)
    assert a.state == "cleared" and a.observed["outcome"] == "reached"
    past = world.client("viewer").get("/api/overview").json()["early_warnings"]
    assert past["items"] == [] and past["past"]["reached"] == 1 and past["past"]["median_lead_s"] > 500


def test_warning_ends_when_the_trend_is_fixed(world, now):
    run(world, now, 900, lambda t: 60 + min(max(0, t - 300), 400) * 0.02 - max(0, t - 700) * 0.03)
    a, = alerts(world)
    assert a.state == "cleared" and a.observed["outcome"] == "eased"
    with session_scope() as s:
        assert not s.scalars(select(Incident).where(Incident.device_id == world.dev)).all()


def test_steady_or_settling_readings_stay_quiet(world, now):
    assert run(world, now, 700, lambda t: 77) is None  # close to the limit, going nowhere
    assert run(world, now + timedelta(hours=1), 700, lambda t: 70 - 8 * 0.99 ** t) is None  # levels off below the limit


def test_warming_up_after_a_start_is_not_a_fault(world, now):
    with session_scope() as s:
        d = s.get(Device, world.dev)
        d.metrics = [*[m for m in d.metrics if m["metric"] != "running"], {"metric": "running", "label": "Running", "unit": "", "role": "state"}]
    world.feed(now - timedelta(seconds=5), [("running", 0)])
    assert run(world, now, 600, lambda t: 40 + t * 0.03, extra=[("running", 1)]) is None


def test_a_warning_does_not_count_down_without_data(world, now):
    run(world, now, 700, lambda t: 60 + max(0, t - 300) * 0.02)
    assert alerts(world, state="active")
    world.detect(now + timedelta(seconds=900))
    a, = alerts(world)
    assert a.state == "cleared" and a.observed["outcome"] == "not_watched"


def test_falling_readings_and_too_little_data():
    fall = [(t * 10.0, 118 - t * 0.5) for t in range(61)]
    p = project(fall, 75, "<", 600, 3600)
    assert abs(p.eta_s - 260) < 1
    assert project(fall, 200, ">", 600, 3600) is None  # moving away from the limit
    assert project(fall[:5], 75, "<", 600, 3600) is None
    assert project([(t * 10.0, 60 + t * 0.001) for t in range(61)], 78, ">", 600, 3600) is None  # far too slow to call
    assert [about(x) for x in (50, 300, 2400, 5400, 172800)] == ["about a minute", "about 5 min", "about 40 min", "about 1.5 h", "about 2 days"]


def test_adding_early_warnings_from_existing_limits(world):
    with session_scope() as s:
        for r in s.scalars(select(DetectionRule).where(DetectionRule.org_id == world.org, DetectionRule.kind == "forecast")):
            s.delete(r)
    assert world.client("operator").post("/api/rules/early-warnings").status_code == 403
    c = world.client("engineer")
    added = c.post("/api/rules/early-warnings").json()["added"]
    rules = c.get("/api/rules").json()
    assert len(added) == sum(r["kind"] == "threshold" for r in rules) == sum(r["kind"] == "forecast" for r in rules)
    assert c.post("/api/rules/early-warnings").json()["added"] == []
    with session_scope() as s:
        assert len([n for n in s.scalars(select(NotificationRule).where(NotificationRule.org_id == world.org)) if "early_warning" in n.triggers]) == 1
    bad = {"name": "x", "kind": "forecast", "severity": "warning", "params": {"metric": "current", "op": ">", "value": 60, "window_s": 5}}
    assert c.post("/api/rules", json=bad).status_code == 422


def test_settling_after_a_load_change_never_warns():
    """The commonest false alarm: a reading climbs quickly to a new, safe level. Checked at many speeds and moments."""
    for tau in (60, 120, 240, 480, 900, 1800):
        for now in range(0, 3600, 40):
            pts = [(t, 62 + 8 * (1 - math.exp(-max(0, t) / tau)) + 0.1 * math.sin(t * 1.7)) for t in range(now - 600, now + 1, 9)]
            assert project(pts, LIMIT, ">", 600, 3600) is None, (tau, now)


def test_the_simulated_plant_in_normal_running_never_warns():
    for dev, metric, op, limit in (("M-204", "winding_temperature", ">", 78), ("M-204", "vibration", ">", 5), ("P-117", "flow", "<", 75), ("C-301", "oil_temperature", ">", 95)):
        for now in range(0, 86400, 300):
            pts = [(t, sum(value(dev, metric, t + i) for i in range(0, 9, 3)) / 3) for t in range(now, now + 601, 9)]
            assert project(pts, limit, op, 600, 3600) is None, (dev, metric, now)
