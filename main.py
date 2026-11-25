# Master Execution Loop for Michael AI
# "Autonomous Edge Security, Multi-Agency Dispatch & Victim Safe Zone Routing"

import argparse
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agents.provincial_threats import get_provincial_threat_level
from agents.zero_tolerance import enforce_zero_tolerance
from agents.self_learning import evaluate_adaptive_threat
from agents.protection_order import ProtectionOrderMonitor, evaluate_public_protection_order
from agents.database_logger import MichaelTelemetryDB
from can_ecu_agent import CanEcuInterceptorHandler
from corpus_callosum import CorpusCallosum, TextGenerationClient
from forensic_vault import ForensicVaultHandler
from michael_ai.hub_services import (
    build_handlers,
)
from michael_ai.hub import create_hub as assemble_hub
from michael_ai.investigation_room.frontal_lobe import FrontalLobeDecision
from relay_controller import RelayControllerHandler


class LocalPerimeterScanner:
    def __init__(
        self,
        frame_reader: Callable[[str], Any | None] | None = None,
        detector: Callable[[Any], list[dict[str, Any]]] | None = None,
    ) -> None:
        self.frame_reader = frame_reader
        self.detector = detector

    def scan(self, zone: str = "North") -> dict[str, Any]:
        if self.frame_reader is None:
            return {"status": "unavailable", "zone": zone, "detections": []}

        frame = self.frame_reader(zone)
        if frame is None:
            return {"status": "unavailable", "zone": zone, "detections": []}

        if self.detector is None:
            return {
                "status": "frame_captured",
                "zone": zone,
                "detector": "unavailable",
                "detections": [],
            }

        return {
            "status": "active",
            "zone": zone,
            "detections": self.detector(frame),
        }


class LocalWaterMeterReader:
    def __init__(
        self, reader: Callable[[], dict[str, Any]] | None = None
    ) -> None:
        self.reader = reader

    def read(self) -> dict[str, Any]:
        if self.reader is None:
            return {"status": "unavailable", "liters": None}
        data = dict(self.reader())
        data.setdefault("status", "ok")
        return data


def run_michael_ai_cycle():
    print("🛡️ Initializing Michael AI Public Space Protection & Safe Zone Guidance Cycle...")
    
    db = MichaelTelemetryDB()
    po_monitor = ProtectionOrderMonitor()
    
    # Active Protection Order
    po_monitor.register_protection_order(
        order_id="PO-2026-9901",
        restrained_name="Restrained Entity",
        face_id="FACE_TARGET_RESTRAINED",
        min_distance_km=5.0
    )
    
    province = "Gauteng"
    provincial_data = get_provincial_threat_level(province)
    print(f"📍 Region Checked: {province} | Risk Tier: {provincial_data.get('risk_tier')}")
    
    # SIMULATION: Public space detection 1.2 km away from victim
    detected_face = "FACE_TARGET_RESTRAINED"
    public_location = "MAMELODI_CENTRAL_TRANSIT_HUB"
    gps_coords = "-25.7231,28.3711"
    current_distance_km = 1.2
    
    # 1. Evaluate Breach, Dispatch Emergency Telemetry, & Generate Safe Route
    public_assessment = evaluate_public_protection_order(
        detected_face_id=detected_face,
        location_name=public_location,
        gps_coords=gps_coords,
        current_distance_km=current_distance_km
    )
    
    print(f"{public_assessment['message']}")
    
    if public_assessment.get("safe_zone"):
        sz = public_assessment["safe_zone"]
        print(f"🗺️ [VICTIM SAFE ROUTING] Threat approaching ({current_distance_km} km)! Immediate evacuation directed to:")
        print(f"   📍 Safe Haven: {sz['name']} ({sz['type']})")
        print(f"   📏 Distance to Safe Zone: {sz['distance_km']} km | Status: {sz['status']}")
    
    if public_assessment["matched"]:
        event_type = f"PUBLIC_SPACE_{public_assessment['status']}"
        severity = "CRITICAL"
    else:
        event_type = "PUBLIC_PASSIVE_MONITORING"
        severity = "LOW"

    # 2. Adaptive Intelligence Check
    adaptive_check = evaluate_adaptive_threat(event_type, severity)
    print(f"🧠 Adaptive Intelligence Check: {adaptive_check['status']}")
    
    # 3. Enforce Zero-Tolerance Directive
    defense_action = enforce_zero_tolerance(event_type, severity)
    print(f"⚡ Zero-Tolerance Directive: {defense_action['action']}")
    
    # 4. Immutably Log Evidence
    db.log_threat(
        event_type=event_type,
        severity=severity,
        action_taken=f"{defense_action['action']} [Routed to: {public_assessment['safe_zone']['name']} | SAPS/GBVF Dispatched]",
        evidence_status="SEALED_CHAIN_OF_CUSTODY_PUBLIC_EVIDENCE_POPIA_COMPLIANT"
    )
    
    print("✅ Public space GBVF defense & victim safe-routing cycle completed successfully.")

def query_water_meter(
    reader: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    result = LocalWaterMeterReader(reader).read()
    if reader is None:
        result.pop("liters")
        result["message"] = "No municipal water-meter data provider is configured."
    return result


def scan_perimeter_camera(
    zone: str = "North",
    *,
    source: str | os.PathLike[str] | int | None = None,
    frame_reader: Callable[[str], Any | None] | None = None,
    detector: Callable[[Any], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    if frame_reader is not None or detector is not None:
        return LocalPerimeterScanner(frame_reader, detector).scan(zone)

    selected_source = (
        source if source is not None
        else os.getenv("CAMERA_SOURCE") or os.getenv("CAMERA_RTSP_URL")
    )
    if selected_source is None or selected_source == "":
        return {
            "status": "unavailable",
            "zone": zone,
            "inference_status": "unavailable",
            "threat_detected": None,
            "gait_profile": "unavailable",
            "message": "No local image/video source or camera device configured.",
        }

    source_text = str(selected_source)
    if not source_text.isdecimal():
        path = Path(source_text)
        if not path.is_file():
            return {
                "status": "unavailable",
                "zone": zone,
                "inference_status": "unavailable",
                "threat_detected": None,
                "gait_profile": "unavailable",
                "message": "Only existing local files and camera device indices are supported.",
            }
        source_text = str(path.resolve())

    try:
        from vision_agent import VisionAgent
    except ModuleNotFoundError as error:
        if error.name not in {"dotenv", "numpy"}:
            raise
        return {
            "status": "unavailable",
            "zone": zone,
            "inference_status": "unavailable",
            "threat_detected": None,
            "gait_profile": "unavailable",
            "message": f"Camera support requires the missing dependency: {error.name}.",
        }

    return VisionAgent().analyze_frame(source_text, zone=zone)


def create_hub(
    config: dict[str, Any] | None = None,
    llm_client: TextGenerationClient | None = None,
    *,
    approver: Callable[[FrontalLobeDecision], bool] | None = None,
) -> CorpusCallosum:
    hub = assemble_hub(config, approver=approver)
    telemetry = hub.telemetry
    forensic_vault = ForensicVaultHandler().handle
    relay_controller = RelayControllerHandler().handle
    can_interceptor = CanEcuInterceptorHandler().handle
    handlers = build_handlers(
        telemetry=telemetry,
        water_meter_handler=lambda _request: query_water_meter(),
        perimeter_handler=lambda request: scan_perimeter_camera(
            request.get("context", {}).get("zone", "North"),
            source=request.get("context", {}).get("source"),
        ),
        forensic_handler=lambda request: forensic_vault(
            payload=request.get("context", {}).get(
                "payload", {"intent": request["intent"]}
            )
        ),
        relay_handler=lambda request: relay_controller(
            action=request.get("action", "status")
        ),
        can_handler=lambda request: can_interceptor(
            command=request.get("context", {}).get("command", "read_telemetry")
        ),
    )
    hub.handlers.update(handlers)
    hub.llm_client = llm_client
    hub.register_tool("water_meter", query_water_meter)
    hub.register_tool("perimeter_camera", scan_perimeter_camera)
    hub.register_agent("yolo_vision", scan_perimeter_camera, include_in_pillars=False)
    for tool, pillar, handler in (
        ("forensic_vault", "forensic_vault", forensic_vault),
        ("relay_controller", "active_interception", relay_controller),
        ("can_interceptor", "can_ecu_interceptor", can_interceptor),
    ):
        hub.register_tool(tool, handler)
        hub.register_agent(pillar, handler, include_in_pillars=False)
    return hub


def main(argv: list[str] | None = None) -> Any:
    parser = argparse.ArgumentParser(description="Route a local Michael AI request.")
    parser.add_argument("--all-nodes", action="store_true", help="Show agent status.")
    parser.add_argument("prompt", nargs="*", help="Request to route locally.")
    args = parser.parse_args(argv)
    prompt = "agent status" if args.all_nodes else " ".join(args.prompt) or "agent status"
    result = create_hub().route_intent(prompt)
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
