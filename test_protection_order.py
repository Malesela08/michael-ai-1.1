from agents.protection_order import ProtectionOrderMonitor


def create_monitor(tmp_path, **kwargs):
    monitor = ProtectionOrderMonitor(tmp_path / "protection-orders.db", **kwargs)
    monitor.register_protection_order(
        "order-1",
        "Restrained Party",
        face_id="face-1",
        min_distance_km=5.0,
    )
    return monitor


def evaluate_breach(monitor):
    return monitor.evaluate_public_space_breach(
        "face-1",
        "local test location",
        "local test coordinates",
        1.0,
    )


def test_breach_dispatch_is_simulated_by_default(tmp_path):
    result = evaluate_breach(create_monitor(tmp_path))

    assert result["dispatch_mode"] == "dry_run"
    assert result["dispatch_status"] == "simulated"
    assert len(result["dispatches"]) == 2
    assert all(
        dispatch["status"] == "simulated"
        and dispatch["mode"] == "dry_run"
        for dispatch in result["dispatches"]
    )


def test_disabled_live_mode_does_not_call_configured_connector(tmp_path):
    calls = []
    monitor = create_monitor(
        tmp_path,
        dispatch_connector=lambda agency, payload: calls.append((agency, payload)),
    )

    result = evaluate_breach(monitor)

    assert calls == []
    assert result["dispatch_mode"] == "dry_run"
    assert result["dispatch_status"] == "simulated"


def test_live_mode_without_connector_is_blocked(tmp_path):
    result = evaluate_breach(
        create_monitor(tmp_path, live_dispatch_enabled=True)
    )

    assert result["dispatch_mode"] == "blocked"
    assert result["dispatch_status"] == "blocked"
    assert all(
        dispatch["status"] == "blocked"
        and "no connector is configured" in dispatch["message"]
        for dispatch in result["dispatches"]
    )


def test_unverified_connector_is_blocked(tmp_path):
    calls = []
    monitor = create_monitor(
        tmp_path,
        live_dispatch_enabled=True,
        dispatch_connector=lambda agency, payload: calls.append((agency, payload)),
    )

    result = evaluate_breach(monitor)

    assert calls == []
    assert result["dispatch_mode"] == "blocked"
    assert result["dispatch_status"] == "blocked"
    assert all(
        "has not been verified" in dispatch["message"]
        for dispatch in result["dispatches"]
    )


def test_live_dispatch_requires_explicit_mode_and_connector(tmp_path):
    calls = []

    def connector(agency, payload):
        calls.append((agency, payload))

    result = evaluate_breach(
        create_monitor(
            tmp_path,
            live_dispatch_enabled=True,
            dispatch_connector_verified=True,
            dispatch_connector=connector,
        )
    )

    assert len(calls) == 2
    assert result["dispatch_mode"] == "live"
    assert result["dispatch_status"] == "connector_invoked"
    assert all(
        dispatch["status"] == "connector_invoked"
        for dispatch in result["dispatches"]
    )
