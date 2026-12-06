from datetime import datetime, timedelta, timezone

import pytest

from app.services.workflow import add_business_minutes, assert_change_transition, calculate_priority, conditions_match, refresh_sla_instances


def test_priority_matrix():
    assert calculate_priority("high", "high") == "1"
    assert calculate_priority("high", "medium") == "2"
    assert calculate_priority("medium", "medium") == "3"
    assert calculate_priority("low", "low") == "4"


def test_change_state_machine():
    assert_change_transition("draft", "submitted")
    assert_change_transition("submitted", "approved")
    assert_change_transition("approved", "implemented")
    assert_change_transition("implemented", "closed")
    with pytest.raises(ValueError):
        assert_change_transition("draft", "implemented")
    with pytest.raises(ValueError):
        assert_change_transition("closed", "submitted")


def test_sla_breach_refresh():
    ticket = {
        "state": "in_progress",
        "created_at": "2026-01-01T00:00:00+00:00",
        "sla_instances": [{"target_type": "resolution", "due_at": "2026-01-01T00:01:00+00:00", "elapsed_seconds": 0, "paused_seconds": 0, "state": "on_track"}],
    }
    assert refresh_sla_instances(ticket)[0]["state"] in {"breached", "on_track", "breaching"}
    paused = dict(ticket, state="on_hold")
    assert refresh_sla_instances(paused)[0]["state"] == "paused"


def test_sla_pause_extends_due_date_when_resumed():
    now = datetime.now(timezone.utc)
    due = now + timedelta(minutes=30)
    paused_at = now - timedelta(hours=1)
    ticket = {
        "state": "in_progress",
        "created_at": (now - timedelta(hours=2)).isoformat(),
        "sla_instances": [{
            "target_type": "resolution",
            "due_at": due.isoformat(),
            "elapsed_seconds": 0,
            "paused_seconds": 0,
            "paused_at": paused_at.isoformat(),
            "state": "paused",
        }],
    }
    refreshed = refresh_sla_instances(ticket)[0]
    assert refreshed["paused_seconds"] >= 3600
    assert refreshed["paused_at"] is None
    assert datetime.fromisoformat(refreshed["due_at"]) >= due + timedelta(minutes=59)


def test_sla_conditions_and_business_schedule():
    record = {"category": "Network", "impact": "high"}
    assert conditions_match(record, {"category": "Network", "impact": ["high", "medium"]})
    assert not conditions_match(record, {"category": "Hardware"})

    friday = datetime(2026, 1, 2, 16, 30, tzinfo=timezone.utc)  # Friday
    due = add_business_minutes(friday, 60, {"workdays": [0, 1, 2, 3, 4], "start_time": "09:00", "end_time": "17:00"})
    assert due.date().isoformat() == "2026-01-05"
    assert due.hour == 9 and due.minute == 30
