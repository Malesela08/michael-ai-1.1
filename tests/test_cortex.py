import pytest

from michael_ai.cortex import CortexEvent, MichaelCortex


def _event(
    event_type: str = "INTRUDER_DETECTED",
    *,
    severity: str = "WARN",
    offline_only: bool = True,
    source: str = "home.gate",
) -> CortexEvent:
    return CortexEvent(
        source=source,
        lobe="SecurityCenter",
        event_type=event_type,
        severity=severity,
        payload={"zone": "north"},
        offline_only=offline_only,
    )


def test_emit_records_before_dispatch_and_notifies_topic_and_wildcard_subscribers():
    cortex = MichaelCortex()
    received = []

    def topic_handler(event):
        assert cortex.incident_timeline == [event]
        received.append(("topic", event))

    cortex.subscribe("INTRUDER_DETECTED", topic_handler)
    cortex.subscribe("*", lambda event: received.append(("all", event)))

    event = _event()
    cortex.emit(event)

    assert received == [("topic", event), ("all", event)]


def test_timeline_is_bounded_and_replay_filters_by_severity():
    cortex = MichaelCortex(max_timeline_events=2)
    cortex.emit(_event("FIRST", severity="INFO"))
    cortex.emit(_event("SECOND", severity="WARN"))
    cortex.emit(_event("THIRD", severity="WARN"))

    replay = cortex.replay_incident(limit=1, severity="WARN")
    assert [entry["event_type"] for entry in replay] == ["THIRD"]
    assert [event.event_type for event in cortex.incident_timeline] == [
        "SECOND",
        "THIRD",
    ]


def test_sync_queue_only_contains_non_offline_warning_or_critical_events():
    cortex = MichaelCortex()
    cortex.emit(_event(severity="WARN", offline_only=True))
    cortex.emit(_event(severity="INFO", offline_only=False))
    cortex.emit(_event(severity="CRITICAL", offline_only=False))

    batch = cortex.drain_cloud_sync_batch()
    assert len(batch) == 1
    assert batch[0]["severity"] == "CRITICAL"
    assert batch[0]["offline_only"] is False
    assert cortex.drain_cloud_sync_batch() == []


def test_sync_queue_is_bounded_and_batch_drain_preserves_remaining_events():
    cortex = MichaelCortex(max_sync_queue=2)
    for source in ("first", "second", "third"):
        cortex.emit(_event(offline_only=False, source=source))

    assert [event["source"] for event in cortex.drain_cloud_sync_batch(1)] == [
        "second"
    ]
    assert [event["source"] for event in cortex.drain_cloud_sync_batch()] == [
        "third"
    ]


@pytest.mark.parametrize(
    ("limit", "expected_count"),
    [(0, 0), (1, 1)],
)
def test_replay_limit_handles_zero_and_positive_values(limit, expected_count):
    cortex = MichaelCortex()
    cortex.emit(_event())

    assert len(cortex.replay_incident(limit=limit)) == expected_count


def test_negative_limits_are_rejected():
    with pytest.raises(ValueError, match="max_timeline_events"):
        MichaelCortex(max_timeline_events=-1)
    with pytest.raises(ValueError, match="limit"):
        MichaelCortex().replay_incident(limit=-1)
    with pytest.raises(ValueError, match="batch_size"):
        MichaelCortex().drain_cloud_sync_batch(batch_size=-1)
