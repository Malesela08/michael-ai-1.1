from michael_ai.investigation_room.analyzer import InvestigationRoom


def test_anomalies_are_targeted_and_expire(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(
        "michael_ai.investigation_room.analyzer.time.monotonic", lambda: now[0]
    )
    analyzer = InvestigationRoom(risk_ttl_seconds=10)

    assessment = analyzer.analyze_telemetry(
        {"target": "can_bus", "severity": "CRITICAL", "reason": "sensor_fault"}
    )
    assert assessment["anomaly_flag"] is True
    assert assessment["anomaly_detected"] is True
    assert analyzer.get_risk_summary("can_bus")["reason"] == "sensor_fault"
    assert analyzer.get_risk_summary("other")["elevated_risk"] is False

    now[0] = 110.0
    assert analyzer.get_risk_summary("can_bus")["elevated_risk"] is True
    now[0] = 110.01
    assert analyzer.get_risk_summary("can_bus")["elevated_risk"] is False


def test_risk_history_is_bounded_and_excludes_policy_events():
    analyzer = InvestigationRoom(max_events=2)
    analyzer.ingest_event(
        {"event": "policy.evaluated", "target": "can_bus", "risk_level": "high"}
    )
    analyzer.ingest_event(
        {"source": "policy_denial", "target": "can_bus", "risk_level": "high"}
    )
    assert analyzer.get_risk_summary("can_bus")["elevated_risk"] is False

    analyzer.analyze_telemetry({"target": "can_bus", "severity": "high"})
    assert analyzer.get_risk_summary("can_bus")["active_high_risk_count"] == 1
    for _ in range(3):
        analyzer.ingest_event(
            {"event": "hitl.rejected", "target": "can_bus", "risk_level": "high"}
        )
    assert analyzer.get_risk_summary("can_bus")["elevated_risk"] is True
    analyzer.ingest_event({"target": "other", "risk_level": "high"})
    analyzer.ingest_event({"target": "other", "risk_level": "high"})
    assert analyzer.get_risk_summary("can_bus")["elevated_risk"] is False
    assert analyzer.get_risk_summary()["event_count"] == 2
