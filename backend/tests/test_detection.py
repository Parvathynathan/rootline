from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.db import session_scope
from app.models import Alert, DetectionRule, Device, Event, Incident, IncidentEvidence, Investigation
from app.services.detection import validate_params


def rows(model, w, **by):
    with session_scope() as s:
        out = s.scalars(select(model).where(model.device_id == w.dev)).all()
        s.expunge_all()
        return [r for r in out if all(getattr(r, k) == v for k, v in by.items())]


def test_threshold_needs_duration_then_clears_with_hysteresis(world, now):
    w, at = world, lambda s: now + timedelta(seconds=s)
    w.feed(at(0), [("winding_temperature", 80)]); w.detect(at(0))
    assert not rows(Alert, w)
    for t in (3, 6):
        w.feed(at(t), [("winding_temperature", 80)])
    w.detect(at(6))
    a, = rows(Alert, w)
    assert a.state == "active" and "above 78 °C" in a.summary
    w.feed(at(9), [("winding_temperature", 76)]); w.detect(at(9))  # below the limit, above the clear value
    assert rows(Alert, w)[0].state == "active"
    w.feed(at(12), [("winding_temperature", 70)]); w.detect(at(12))
    assert rows(Alert, w)[0].state == "cleared"


def test_flapping_inside_the_cooldown_is_one_alert(world, now):
    t = 0
    for _ in range(4):
        for v in (80, 80, 80, 70, 70):
            w_now = now + timedelta(seconds=t)
            world.feed(w_now, [("winding_temperature", v)]); world.detect(w_now)
            t += 4
    a, = rows(Alert, world)
    assert a.occurrences == 4


def test_a_warning_alone_does_not_open_an_incident(world, now):
    for t in (0, 6):
        world.feed(now + timedelta(seconds=t), [("vibration", 6)])
    world.detect(now + timedelta(seconds=6))
    assert len(rows(Alert, world)) == 1 and not rows(Incident, world)


def test_trip_opens_one_incident_holding_everything_related(world, now):
    world.trip(now)
    for t in range(2, 30, 4):  # the same trip reported again and again
        world.feed(now + timedelta(seconds=t), events=[("critical", "THERMAL_TRIP", "Winding temperature reached the trip limit")])
        world.detect(now + timedelta(seconds=t))
    inc, = rows(Incident, world)
    assert inc.severity == "critical" and inc.verification == "suspected"
    trip, = [a for a in rows(Alert, world) if a.rule_name == "Protective trip"]
    assert trip.occurrences == 8
    with session_scope() as s:
        ev = s.scalars(select(IncidentEvidence).where(IncidentEvidence.incident_id == inc.id)).all()
        first = next(e for e in ev if e.kind == "event")
        assert first.snapshot["raw"] == {"code": "THERMAL_TRIP"}
        assert s.get(Event, int(first.ref_id)).incident_id == inc.id
    assert len(rows(Investigation, world)) == 1


def test_repeated_error_counts_the_same_message(world, now):
    with session_scope() as s:
        s.get(Device, world.dev).device_type = "application"
    for i in range(4):
        world.feed(now + timedelta(seconds=i), events=[("error", "", f"Timeout after {i} ms")])
    world.detect(now + timedelta(seconds=4))
    assert not rows(Incident, world)
    world.feed(now + timedelta(seconds=5), events=[("error", "", "Timeout after 99 ms")])
    world.detect(now + timedelta(seconds=5))
    assert len(rows(Incident, world)) == 1


def test_silent_device_is_reported_once_and_clears(world, now):
    world.feed(now, [("vibration", 2)])
    for t in (59, 70, 200):
        world.detect(now + timedelta(seconds=t))
    a, = rows(Alert, world)
    assert a.kind == "heartbeat" and len(rows(Incident, world)) == 1
    world.feed(now + timedelta(seconds=210), [("vibration", 2)]); world.detect(now + timedelta(seconds=211))
    assert rows(Alert, world)[0].state == "cleared"


def test_no_false_silence_while_the_platform_was_not_listening(world, now):
    world.feed(now - timedelta(minutes=20), [("vibration", 2)])
    world.detect(now, watching_since=now - timedelta(seconds=10))
    assert not rows(Alert, world)


def test_rate_of_change(world, now):
    with session_scope() as s:
        s.add(DetectionRule(org_id=world.org, name="Jump", kind="rate_of_change", severity="warning",
                            params=validate_params("rate_of_change", {"metric": "current", "window_s": 30, "baseline_s": 300, "change_pct": 40})))
    for t in range(-300, 0, 10):
        world.feed(now + timedelta(seconds=t), [("current", 40 if t < -30 else 41)])
    world.detect(now)
    assert not rows(Alert, world)
    for t in range(0, 40, 10):
        world.feed(now + timedelta(seconds=t), [("current", 62)])
    world.detect(now + timedelta(seconds=31))
    assert [a.rule_name for a in rows(Alert, world)] == ["Jump"]


@pytest.mark.parametrize("how", ["mute", "suppress", "monitoring"])
def test_maintenance_switches_silence_alerts(world, now, how):
    with session_scope() as s:
        d = s.get(Device, world.dev)
        if how == "mute":
            for r in s.scalars(select(DetectionRule).where(DetectionRule.org_id == world.org)):
                r.muted_until = now + timedelta(hours=1)
        elif how == "suppress":
            d.suppressed_until = now + timedelta(hours=1)
        else:
            d.monitoring_enabled = False
    world.trip(now)
    assert not rows(Alert, world) and not rows(Incident, world)


@pytest.mark.parametrize("kind,params", [("threshold", {"metric": "x", "op": ">", "value": "hot"}), ("threshold", {"metric": "x", "op": ">", "value": 5, "clear_value": 9}),
                                         ("threshold", {"op": ">"}), ("alarm_pattern", {}), ("repeated_error", {"count": 1}), ("nonsense", {})])
def test_rule_parameters_are_validated(kind, params):
    with pytest.raises(ValueError):
        validate_params(kind, params)


def test_tenants_do_not_trigger_each_other(world, now):
    from tests.conftest import World
    other = World()
    world.trip(now)
    other.detect(now)
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(Incident).where(Incident.org_id == other.org)) == 0
