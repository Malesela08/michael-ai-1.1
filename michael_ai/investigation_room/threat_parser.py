"""Deterministic threat bulletin parser (zero external dependencies)."""

import re
from datetime import datetime
from typing import Optional
from uuid import uuid4

from .threat_schemas import (
    ThreatBulletin,
    ThreatLocation,
    ThreatSeverity,
    ThreatType,
    TimeWindow,
    TacticalVector,
    SourceType,
)


class ThreatBulletinParser:
    """
    Rules-only, deterministic parser for threat bulletins.
    
    Zero external model dependency → Fast, offline-safe, fully testable.
    Uses regex patterns and hardcoded rules to extract structured threat data
    from unstructured bulletin text.
    """

    # Provincial hotspots (from threat_intelligence.json and provincial_threats.py)
    PROVINCIAL_HOTSPOTS = {
        "Gauteng": [
            "Pretoria", "Tshwane", "Johannesburg", "The Orchards", 
            "Midrand", "Sandton", "Fourways", "Rosebank"
        ],
        "Western Cape": [
            "Cape Town", "Stellenbosch", "Paarl", "Bellville",
            "Mitchells Plain", "Athlone"
        ],
        "KwaZulu-Natal": [
            "Durban", "Pietermaritzburg", "Pinetown", "Umhlanga"
        ],
        "Eastern Cape": ["Port Elizabeth", "East London"],
        "Free State": ["Bloemfontein", "Welkom"],
        "Mpumalanga": ["Nelspruit", "Witbank"],
        "Limpopo": ["Polokwane", "Thohoyandou"],
        "North West": ["Rustenburg", "Mafikeng"],
        "Northern Cape": ["Kimberley"],
    }

    # Threat vector patterns (keywords + threat type mappings)
    THREAT_VECTOR_PATTERNS = {
        ThreatType.VEHICLE_HIJACKING: [
            r"\bhijack", r"\bcarjack", r"\bvehicle.{0,20}(steal|stolen|taken)",
            r"\bgate.{0,10}ambush", r"\bkey.{0,10}fob", r"\bECU", r"\bOBD",
            r"\bimmobilizer", r"\bdriveway", r"\bperimeter.{0,10}intercept"
        ],
        ThreatType.ARMED_ROBBERY: [
            r"\barmed.{0,10}rob", r"\bgun", r"\brifle", r"\bfiream",
            r"\bviolent", r"\bhouse.{0,10}rob", r"\bhand.{0,10}bag"
        ],
        ThreatType.HOME_INVASION: [
            r"\bhome.{0,10}invasion", r"\bhouse.{0,10}break", r"\bburglary",
            r"\bbreak.{0,10}in", r"\brising.{0,20}hill"
        ],
        ThreatType.CABLE_THEFT: [
            r"\bcable.{0,10}theft", r"\bcable.{0,10}steal", r"\bcopper.{0,10}theft",
            r"\binfrastructure.{0,10}damage", r"\boutage"
        ],
        ThreatType.INFRASTRUCTURE_SABOTAGE: [
            r"\binfrastructure.{0,20}sab", r"\bpower.{0,10}cut", r"\bwater.{0,10}cut",
            r"\btelecoms.{0,10}down", r"\nutility.{0,10}damage"
        ],
        ThreatType.PERIMETER_BREACH: [
            r"\bperimeter.{0,10}breach", r"\bfence.{0,10}cut", r"\bgate.{0,10}forced",
            r"\bsecurity.{0,10}fence", r"\bperimeter.{0,10}intrusion"
        ],
        ThreatType.ARMED_ASSAULT: [
            r"\barms?ed.{0,10}assault", r"\bviolent.{0,10}assault", r"\battack",
            r"\bstabbing", r"\bshoot"
        ],
        ThreatType.PROPERTY_THEFT: [
            r"\bproperty.{0,10}theft", r"\bburglary", r"\btheft",
            r"\btools?.{0,10}stolen", r"\bequipment.{0,10}stolen"
        ],
        ThreatType.VEHICLE_THEFT: [
            r"\bvehicle.{0,10}theft", r"\bcar.{0,10}stolen", r"\bcar.{0,10}theft",
            r"\bauto.{0,10}theft"
        ],
        ThreatType.FORCED_ENTRY: [
            r"\bforced.{0,10}entry", r"\bsecurity.{0,10}door", r"\bbarrier.{0,10}breached",
            r"\bfast.{0,10}break.{0,10}entry"
        ],
    }

    # Severity indicators
    SEVERITY_PATTERNS = {
        ThreatSeverity.CRITICAL: [
            r"\bcritical", r"\bsevere", r"\bimmediate", r"\bURGENT",
            r"\blive.{0,10}threat", r"\bactive.{0,10}incident"
        ],
        ThreatSeverity.HIGH: [
            r"\bhigh.risk", r"\bhigh.priority", r"\belevated", r"\bactive",
            r"\binfluencing.{0,20}response"
        ],
        ThreatSeverity.MEDIUM: [
            r"\bmoderate", r"\bmedium", r"\bincident", r"\breport"
        ],
        ThreatSeverity.LOW: [
            r"\bminor", r"\bpetty", r"\bsmall", r"\binfo"
        ],
    }

    # Time window patterns (morning rush, evening return, etc.)
    TIME_PATTERNS = {
        "morning_rush": (
            r"\bmorning", r"\b6.*9\s*am", r"\b06:00.*09:00",
            r"\beach\s*morning", r"\bdawn"
        ),
        "evening_return": (
            r"\bevening", r"\b6.*9\s*pm", r"\b18:00.*21:00",
            r"\beach\s*evening", r"\bdusk"
        ),
        "night": (
            r"\bnight", r"\b9\s*pm.*5\s*am", r"\b21:00.*05:00",
            r"\blow\s*light", r"\bdarkness"
        ),
    }

    # Tactical vectors (weapons, tools, methods)
    TACTICAL_PATTERNS = {
        "driveway_blocking": [r"\bdriveway.{0,10}block"],
        "signal_jamming": [r"\bsignal.{0,10}jam", r"\bkey.{0,10}fob.{0,10}jam"],
        "ecu_tampering": [r"\bECU", r"\bOBD.*interfac", r"\bimmobilizer.{0,10}hack"],
        "gate_forcing": [r"\bgate.{0,10}forc", r"\bbarrier.{0,10}break"],
        "tool_theft": [r"\btools?.{0,10}stolen", r"\bequipment", r"\bpower.{0,10}tools?"],
    }

    def __init__(self):
        """Initialize parser with compiled regex patterns."""
        self._compile_patterns()

    def _compile_patterns(self):
        """Pre-compile all regex patterns for performance."""
        self.compiled_threat_patterns = {}
        for threat_type, patterns in self.THREAT_VECTOR_PATTERNS.items():
            self.compiled_threat_patterns[threat_type] = [
                re.compile(p, re.IGNORECASE | re.MULTILINE) for p in patterns
            ]

        self.compiled_severity_patterns = {}
        for severity, patterns in self.SEVERITY_PATTERNS.items():
            self.compiled_severity_patterns[severity] = [
                re.compile(p, re.IGNORECASE) for p in patterns
            ]

        self.compiled_time_patterns = {}
        for time_key, patterns in self.TIME_PATTERNS.items():
            self.compiled_time_patterns[time_key] = [
                re.compile(p, re.IGNORECASE) for p in patterns
            ]

        self.compiled_tactical_patterns = {}
        for tactic, patterns in self.TACTICAL_PATTERNS.items():
            self.compiled_tactical_patterns[tactic] = [
                re.compile(p, re.IGNORECASE) for p in patterns
            ]

    def parse(
        self,
        text: str,
        province: Optional[str] = None,
        source_type: SourceType = SourceType.UNKNOWN,
        source_url: Optional[str] = None,
        reported_at: Optional[datetime] = None,
    ) -> ThreatBulletin:
        """
        Parse unstructured threat bulletin text into ThreatBulletin.
        
        Args:
            text: Raw threat bulletin text
            province: Expected province (auto-detected if None)
            source_type: Type of bulletin source
            source_url: URL of bulletin (if any)
            reported_at: When the threat was reported
            
        Returns:
            Structured ThreatBulletin object
        """
        text_lower = text.lower()

        # Extract threat type with confidence
        threat_type, confidence = self._extract_threat_type(text_lower)
        
        # Extract severity
        severity = self._extract_severity(text_lower)
        
        # Extract province and location
        location = self._extract_location(text, province)
        
        # Extract time window
        time_window = self._extract_time_window(text_lower)
        
        # Extract tactical vectors
        tactical_vectors = self._extract_tactical_vectors(text_lower)
        
        # Extract incident count
        incident_count = self._extract_incident_count(text_lower)
        
        # Boost confidence if severity is CRITICAL and has strong indicators
        if severity == ThreatSeverity.CRITICAL and confidence < 0.5:
            # Check for strong severity markers
            if any(re.search(pattern, text_lower) for pattern in [r"\bcritical", r"\bactive.{0,10}incident", r"\burgen"]):
                confidence = max(confidence, 0.6)  # Minimum 60% if CRITICAL with markers
        
        # Create bulletin
        bulletin = ThreatBulletin(
            bulletin_id=f"tb-{uuid4().hex[:12]}",
            source_type=source_type,
            threat_type=threat_type,
            severity=severity,
            location=location,
            time_window=time_window,
            reported_at=reported_at or datetime.utcnow(),
            description=text[:500],  # First 500 chars as summary
            incident_count=incident_count,
            tactical_vectors=tactical_vectors,
            raw_text=text,
            source_url=source_url,
            confidence_score=confidence,
        )

        return bulletin

    def _extract_threat_type(self, text: str) -> tuple[ThreatType, float]:
        """
        Identify threat type from text patterns.
        Returns threat type and confidence score (0.0-1.0).
        """
        matches = {}

        for threat_type, patterns in self.compiled_threat_patterns.items():
            match_count = sum(1 for p in patterns if p.search(text))
            if match_count > 0:
                matches[threat_type] = match_count

        if not matches:
            return ThreatType.GENERAL_INTRUSION, 0.1

        # Confidence based on number of matching patterns
        best_type = max(matches, key=matches.get)
        confidence = min(0.95, (matches[best_type] / 5.0))

        return best_type, confidence

    def _extract_severity(self, text: str) -> ThreatSeverity:
        """Extract threat severity level from text."""
        for severity, patterns in self.compiled_severity_patterns.items():
            if any(p.search(text) for p in patterns):
                return severity

        # Default to MEDIUM
        return ThreatSeverity.MEDIUM

    def _extract_location(
        self, text: str, expected_province: Optional[str] = None
    ) -> ThreatLocation:
        """Extract location (province, city, area) from text."""
        province = expected_province
        city = None
        area = None
        hotspot = None

        # Try to find province name first
        if not province:
            provinces = [
                "Gauteng", "Western Cape", "KwaZulu-Natal", "Eastern Cape",
                "Free State", "Mpumalanga", "Limpopo", "North West", "Northern Cape"
            ]
            for prov in provinces:
                if re.search(rf"\b{prov}\b", text, re.IGNORECASE):
                    province = prov
                    break

        # If no province found, try to find city and infer province from it
        if not province:
            for prov, hotspots in self.PROVINCIAL_HOTSPOTS.items():
                for hotspot_name in hotspots:
                    if re.search(rf"\b{hotspot_name}\b", text, re.IGNORECASE):
                        province = prov
                        city = hotspot_name
                        hotspot = hotspot_name
                        break
                if province:
                    break

        # Default to Gauteng if still not found
        if not province:
            province = "Gauteng"

        # Try to find city/hotspot if not already found
        if not city and province in self.PROVINCIAL_HOTSPOTS:
            for hotspot_name in self.PROVINCIAL_HOTSPOTS[province]:
                if re.search(rf"\b{hotspot_name}\b", text, re.IGNORECASE):
                    city = hotspot_name
                    hotspot = hotspot_name
                    break

        return ThreatLocation(province=province, city=city, area=area, hotspot=hotspot)

    def _extract_time_window(self, text: str) -> Optional[TimeWindow]:
        """Extract time window when threat occurred."""
        time_desc = None

        # Check for time descriptors
        for time_key, patterns in self.compiled_time_patterns.items():
            if any(p.search(text) for p in patterns):
                time_desc = time_key
                break

        if not time_desc:
            return None

        # Map to actual times
        time_map = {
            "morning_rush": TimeWindow(start_time="06:00", end_time="09:00", description="Morning Rush"),
            "evening_return": TimeWindow(start_time="18:00", end_time="21:00", description="Evening Return"),
            "night": TimeWindow(start_time="21:00", end_time="05:00", description="Night"),
        }

        return time_map.get(time_desc)

    def _extract_tactical_vectors(self, text: str) -> list[TacticalVector]:
        """Extract tactical vectors (methods, tools) from text."""
        vectors = []

        for tactic, patterns in self.compiled_tactical_patterns.items():
            if any(p.search(text) for p in patterns):
                vectors.append(
                    TacticalVector(
                        method=tactic.replace("_", " ").title(),
                        tools_used=[tactic],
                    )
                )

        return vectors

    def _extract_incident_count(self, text: str) -> int:
        """Extract number of incidents mentioned."""
        # Look for patterns like "X incidents", "X reports", "X hijackings", etc.
        # Allow optional words between number and keyword (e.g., "7 vehicle hijackings")
        match = re.search(r"\b(\d+)\s+(?:\w+\s+)*(incidents?|reports?|occurrences?|cases?|attacks?|hijacks?|robberies?|thefts?|assaults?|hijackings?)", text, re.IGNORECASE)
        if match:
            try:
                return int(match.group(1))
            except ValueError:
                pass
        return 1
