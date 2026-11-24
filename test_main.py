from types import SimpleNamespace

import numpy as np
import pytest

import vision_agent
from main import (
    LocalPerimeterScanner,
    LocalWaterMeterReader,
    create_hub,
    main,
    query_water_meter,
    scan_perimeter_camera,
)
from vision_agent import VisionAgent


@pytest.fixture(autouse=True)
def provide_cv2_stub_when_unavailable(monkeypatch):
    if vision_agent.cv2 is None:
        monkeypatch.setattr(
            vision_agent,
            "cv2",
            SimpleNamespace(
                COLOR_BGR2GRAY=0,
                imread=lambda _path: None,
                VideoCapture=lambda _source: None,
                cvtColor=lambda frame, _conversion: frame,
            ),
        )


def test_create_hub_registers_available_tools():
    hub = create_hub()
    assert {
        "water_meter",
        "perimeter_camera",
        "forensic_vault",
        "relay_controller",
        "can_interceptor",
    } <= hub.registered_tools.keys()
    assert "yolo_vision" in hub.agent_handlers
    assert hub.active_agents["forensic_vault"]["status"] == "configured"
    assert hub.active_agents["active_interception"]["status"] == "configured"
    assert hub.active_agents["can_ecu_interceptor"]["status"] == "configured"
    assert {
        "forensic_vault",
        "active_interception",
        "can_ecu_interceptor",
    } <= hub.agent_handlers.keys()
    assert len(hub.active_agents) == 13
    assert hub.llm_client is None


def test_create_hub_uses_explicit_client_only_for_unmatched_requests():
    class FakeClient:
        def __init__(self):
            self.prompts = []

        def generate(self, prompt):
            self.prompts.append(prompt)
            return {"status": "active", "response": "Local answer"}

    client = FakeClient()
    hub = create_hub(llm_client=client)
    assert hub.route_intent("check water meter")["status"] == "unavailable"
    assert client.prompts == []
    assert hub.route_intent("explain the situation") == {
        "status": "active",
        "response": "Local answer",
    }
    assert client.prompts == ["explain the situation"]


def test_water_meter_does_not_claim_placeholder_reading_is_live():
    assert query_water_meter() == {
        "status": "unavailable",
        "message": "No municipal water-meter data provider is configured.",
    }


def test_local_water_reader_uses_only_explicit_reader():
    assert LocalWaterMeterReader().read() == {
        "status": "unavailable",
        "liters": None,
    }
    assert query_water_meter(lambda: {"liters": 12.5}) == {
        "liters": 12.5,
        "status": "ok",
    }


def test_local_perimeter_scanner_reports_missing_reader_or_detector():
    assert LocalPerimeterScanner().scan() == {
        "status": "unavailable",
        "zone": "North",
        "detections": [],
    }
    assert LocalPerimeterScanner(lambda _zone: None).scan("South") == {
        "status": "unavailable",
        "zone": "South",
        "detections": [],
    }
    assert LocalPerimeterScanner(lambda _zone: object()).scan("West") == {
        "status": "frame_captured",
        "zone": "West",
        "detector": "unavailable",
        "detections": [],
    }


def test_local_perimeter_scanner_calls_explicit_local_reader_and_detector():
    calls = []

    def frame_reader(zone):
        calls.append(("reader", zone))
        return "local frame"

    def detector(frame):
        calls.append(("detector", frame))
        return [{"label": "person", "confidence": 0.8}]

    result = scan_perimeter_camera(
        "East",
        frame_reader=frame_reader,
        detector=detector,
    )

    assert result == {
        "status": "active",
        "zone": "East",
        "detections": [{"label": "person", "confidence": 0.8}],
    }
    assert calls == [("reader", "East"), ("detector", "local frame")]


def test_hub_can_route_does_not_claim_live_vehicle_telemetry():
    result = create_hub().route_intent("Check vehicle CAN bus status.")

    assert result["status"] == "simulation_only"
    assert result["metrics"] is None
    assert result["hardware_read"] is False


def test_camera_tool_reports_missing_stream_configuration(monkeypatch):
    monkeypatch.delenv("CAMERA_SOURCE", raising=False)
    monkeypatch.delenv("CAMERA_RTSP_URL", raising=False)
    result = scan_perimeter_camera("North")
    assert result["status"] == "unavailable"
    assert result["inference_status"] == "unavailable"
    assert result["zone"] == "North"
    assert result["message"] == (
        "No local image/video source or camera device configured."
    )


def test_camera_reports_missing_vision_dependency(monkeypatch):
    import builtins

    original_import = builtins.__import__

    def missing_vision_dependency(name, *args, **kwargs):
        if name == "vision_agent":
            raise ModuleNotFoundError("No module named 'dotenv'", name="dotenv")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", missing_vision_dependency)
    result = scan_perimeter_camera(source=0)
    assert result["status"] == "unavailable"
    assert result["zone"] == "North"
    assert "dotenv" in result["message"]


def test_vision_agent_reports_processed_frame_without_claiming_inference(
    monkeypatch, tmp_path
):
    frame_path = tmp_path / "frame.jpg"
    frame_path.touch()
    monkeypatch.setattr(
        "vision_agent.cv2.imread",
        lambda _path: np.full((480, 640, 3), 128, dtype="uint8"),
    )
    result = VisionAgent().analyze_frame(frame_path)
    assert result == {
        "status": "frame_processed",
        "zone": "North",
        "camera_status": "not_applicable",
        "resolution": "640x480",
        "frame_brightness": 128.0,
        "model": "YOLOv8-Nano-Edge",
        "inference_status": "unavailable",
        "threat_detected": None,
        "gait_profile": "unavailable",
        "message": (
            "Frame captured and brightness measured; YOLO inference is not configured."
        ),
    }


def test_camera_stream_configuration_does_not_open_network(monkeypatch):
    monkeypatch.delenv("CAMERA_SOURCE", raising=False)
    monkeypatch.setenv("CAMERA_RTSP_URL", "rtsp://camera.local:554/live")
    def unexpected_capture(_source):
        raise AssertionError("Network sources must not be opened")

    monkeypatch.setattr("vision_agent.cv2.VideoCapture", unexpected_capture)
    result = scan_perimeter_camera("South")
    assert result["status"] == "unavailable"
    assert result["inference_status"] == "unavailable"
    assert result["zone"] == "South"
    assert "Only existing local files" in result["message"]


def test_explicit_network_camera_source_does_not_open_network(monkeypatch):
    def unexpected_capture(_source):
        raise AssertionError("Network sources must not be opened")

    monkeypatch.setattr("vision_agent.cv2.VideoCapture", unexpected_capture)
    result = scan_perimeter_camera(source="https://camera.local/frame")
    assert result["status"] == "unavailable"
    assert result["zone"] == "North"


def test_numeric_camera_source_uses_device_index(monkeypatch):
    monkeypatch.setenv("CAMERA_SOURCE", "0")
    captured_sources = []

    class FakeCapture:
        def isOpened(self):
            return True

        def read(self):
            return True, np.full((240, 320, 3), 96, dtype="uint8")

        def release(self):
            pass

    def capture_source(source):
        captured_sources.append(source)
        return FakeCapture()

    monkeypatch.setattr("vision_agent.cv2.VideoCapture", capture_source)

    result = scan_perimeter_camera("North")

    assert captured_sources == [0]
    assert result["status"] == "frame_processed"
    assert result["camera_status"] == "video_frame_captured"


def test_vision_agent_reads_local_video_frames(monkeypatch, tmp_path):
    video_path = tmp_path / "clip.mp4"
    video_path.touch()

    class FakeCapture:
        def isOpened(self):
            return True

        def read(self):
            return True, np.full((240, 320, 3), 96, dtype="uint8")

        def release(self):
            pass

    monkeypatch.setattr("vision_agent.cv2.imread", lambda _path: None)
    monkeypatch.setattr(
        "vision_agent.cv2.VideoCapture", lambda source: FakeCapture()
    )

    result = VisionAgent().analyze_frame(video_path)

    assert result["status"] == "frame_processed"
    assert result["camera_status"] == "video_frame_captured"
    assert result["resolution"] == "320x240"
    assert result["frame_brightness"] == 96.0


def test_camera_route_accepts_explicit_source(monkeypatch, tmp_path):
    video_path = tmp_path / "clip.mp4"
    video_path.touch()
    monkeypatch.delenv("CAMERA_SOURCE", raising=False)
    monkeypatch.delenv("CAMERA_RTSP_URL", raising=False)

    class FakeCapture:
        def isOpened(self):
            return True

        def read(self):
            return True, np.full((240, 320, 3), 96, dtype="uint8")

        def release(self):
            pass

    monkeypatch.setattr("vision_agent.cv2.imread", lambda _path: None)
    monkeypatch.setattr(
        "vision_agent.cv2.VideoCapture", lambda _source: FakeCapture()
    )

    result = create_hub().route_intent(
        "Check the South perimeter camera.",
        context={"source": str(video_path)},
    )

    assert result["status"] == "frame_processed"
    assert result["zone"] == "South"
    assert result["camera_status"] == "video_frame_captured"


def test_cli_routes_water_meter_request(monkeypatch):
    import sys

    monkeypatch.setattr(sys, "argv", ["main.py", "check", "water", "meter"])

    result = main()
    assert result == {
        "status": "unavailable",
        "message": "No municipal water-meter data provider is configured.",
    }


def test_all_nodes_flag_reports_status_without_claiming_activation(monkeypatch):
    import sys

    monkeypatch.setattr(sys, "argv", ["main.py", "--all-nodes"])

    result = main()

    assert result["corpus_callosum_status"] == "operational"
    assert result["pillars"]["yolo_vision"]["status"] == "configured"
    assert result["pillars"]["rf_spectrum_monitor"]["status"] == "unavailable"
