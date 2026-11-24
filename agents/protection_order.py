# Protection Order Proximity, Public Space & Safe Zone Guidance Engine for Michael AI
# Multi-agency dispatch is simulation-only unless explicitly configured.

import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime


logger = logging.getLogger(__name__)


class ProtectionOrderMonitor:
    def __init__(
        self,
        db_path="michael_telemetry.db",
        *,
        live_dispatch_enabled: bool = False,
        dispatch_connector_verified: bool = False,
        dispatch_connector: Callable[[str, dict[str, str]], object] | None = None,
    ):
        self.db_path = db_path
        self.live_dispatch_enabled = live_dispatch_enabled
        self.dispatch_connector_verified = dispatch_connector_verified
        self.dispatch_connector = dispatch_connector
        self._init_db()

    def _init_db(self):
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS protection_orders (
                    order_id TEXT PRIMARY KEY,
                    restrained_name TEXT,
                    restricted_vehicle_plate TEXT,
                    restricted_face_id TEXT,
                    min_allowed_distance_km REAL,
                    status TEXT
                )
            ''')
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"⚠️ DB Init Error: {e}")

    def register_protection_order(self, order_id: str, restrained_name: str, plate: str = "", face_id: str = "", min_distance_km: float = 5.0):
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute('''
                INSERT OR REPLACE INTO protection_orders 
                (order_id, restrained_name, restricted_vehicle_plate, restricted_face_id, min_allowed_distance_km, status)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (order_id, restrained_name, plate, face_id, min_distance_km, "ACTIVE"))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"⚠️ Registration Error: {e}")
            return False

    def recommend_safe_zone(self, current_victim_loc: str) -> dict:
        """
        Calculates and recommends the nearest high-security public sanctuary or police facility
        if the victim is away from home during a breach.
        """
        # Simulated edge lookup for nearest secure facilities in the active zone
        safe_havens = [
            {"name": "SAPS Mamelodi East Police Station", "type": "POLICE_STATION", "distance_km": 0.8, "status": "24/7_ACTIVE_ARMED_GUARD"},
            {"name": "Mamelodi Regional Hospital Security Hub", "type": "HOSPITAL_SECURITY", "distance_km": 1.4, "status": "24/7_PATROLLED"},
            {"name": "Denlyn Mall Security Control Office", "type": "PRIVATE_SECURITY_HUB", "distance_km": 2.1, "status": "MONITORED_ZONE"}
        ]
        
        # Sort by closest safe facility
        closest_safe_zone = sorted(safe_havens, key=lambda x: x["distance_km"])[0]
        return closest_safe_zone

    def evaluate_public_space_breach(self, detected_face_id: str, location_name: str, gps_coords: str, current_distance_km: float) -> dict:
        matched = False
        restrained_party = "UNKNOWN"
        order_num = None
        allowed_min_dist = 5.0

        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute("SELECT order_id, restrained_name, restricted_face_id, min_allowed_distance_km FROM protection_orders WHERE status = 'ACTIVE'")
            orders = cursor.fetchall()
            conn.close()

            for order_id, name, face_id, min_dist in orders:
                if detected_face_id and face_id and detected_face_id.upper() == face_id.upper():
                    matched = True
                    restrained_party = name
                    order_num = order_id
                    allowed_min_dist = min_dist
                    break
        except Exception as e:
            print(f"⚠️ Evaluation Error: {e}")

        safe_zone_suggestion = None
        dispatch_mode = "not_applicable"
        dispatch_status = "not_required"

        if matched:
            if current_distance_km <= allowed_min_dist:
                status = "PUBLIC_SPACE_CRITICAL_BREACH"
                threat_level = "CRITICAL"
                action = "DISPATCH_SAPS_AND_GBVF_ORGANIZATIONS_AND_ROUTE_VICTIM"
                
                dispatches = self._dispatch_multi_agency_alert(order_num, restrained_party, location_name, gps_coords, current_distance_km)
                dispatch_mode = dispatches[0]["mode"]
                statuses = {dispatch["status"] for dispatch in dispatches}
                dispatch_status = (
                    statuses.pop() if len(statuses) == 1 else "partial"
                )
                
                # Calculate safest destination for victim
                safe_zone_suggestion = self.recommend_safe_zone(location_name)
                
                msg = f"🚨 [PUBLIC SPACE BREACH] Restrained party '{restrained_party}' detected at {location_name} ({current_distance_km:.1f} km away)!"
            else:
                status = "MONITORING_PROXIMITY"
                threat_level = "PASSIVE"
                action = "LOG_LOCATION"
                dispatches = []
                msg = f"ℹ️ {restrained_party} detected at {current_distance_km:.1f} km distance in public space."
        else:
            status = "CLEAR"
            threat_level = "CLEAR"
            action = "PASSIVE_LOGGING"
            dispatches = []
            msg = "No restricted face match detected."

        return {
            "matched": matched,
            "order_id": order_num,
            "restrained_party": restrained_party,
            "location_name": location_name,
            "gps_coords": gps_coords,
            "distance_km": current_distance_km,
            "status": status,
            "threat_level": threat_level,
            "action": action,
            "dispatches": dispatches,
            "dispatch_mode": dispatch_mode,
            "dispatch_status": dispatch_status,
            "safe_zone": safe_zone_suggestion,
            "message": msg
        }

    def _dispatch_multi_agency_alert(self, order_id: str, restrained_party: str, location: str, gps: str, dist_km: float) -> list:
        timestamp = datetime.now().isoformat()
        saps_payload = f"SAPS_EMERGENCY|ORDER:{order_id}|RESTRAINED:{restrained_party}|LOC:{location}|GPS:{gps}|DIST:{dist_km:.1f}km|TS:{timestamp}"
        gbvf_org_payload = f"GBVF_SUPPORT_ALERT|ORDER:{order_id}|LOC:{location}|GPS:{gps}|VICTIM_ASSIST_REQUIRED|TS:{timestamp}"

        alerts = [
            ("SAPS_NATIONAL_DISPATCH", saps_payload),
            ("GBVF_COMMAND_CENTRE_AND_SHELTERS", gbvf_org_payload),
        ]

        if self.live_dispatch_enabled is not True:
            return [
                {"agency": agency, "status": "simulated", "mode": "dry_run"}
                for agency, _payload in alerts
            ]

        if self.dispatch_connector is None:
            return [
                {
                    "agency": agency,
                    "status": "blocked",
                    "mode": "blocked",
                    "message": "Live dispatch is enabled but no connector is configured.",
                }
                for agency, _payload in alerts
            ]

        if self.dispatch_connector_verified is not True:
            return [
                {
                    "agency": agency,
                    "status": "blocked",
                    "mode": "blocked",
                    "message": "Live dispatch connector has not been verified.",
                }
                for agency, _payload in alerts
            ]

        dispatches = []
        for agency, payload in alerts:
            try:
                self.dispatch_connector(agency, {"payload": payload})
            except Exception as error:
                logger.exception("Configured dispatch connector failed for %s.", agency)
                dispatches.append(
                    {
                        "agency": agency,
                        "status": "connector_error",
                        "mode": "live",
                        "message": str(error),
                    }
                )
            else:
                dispatches.append(
                    {
                        "agency": agency,
                        "status": "connector_invoked",
                        "mode": "live",
                    }
                )
        return dispatches


def evaluate_public_protection_order(detected_face_id: str, location_name: str, gps_coords: str, current_distance_km: float) -> dict:
    monitor = ProtectionOrderMonitor()
    return monitor.evaluate_public_space_breach(detected_face_id, location_name, gps_coords, current_distance_km)
