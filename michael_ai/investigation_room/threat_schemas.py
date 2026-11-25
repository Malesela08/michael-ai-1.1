"""Threat bulletin data structures and schema definitions."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class ThreatSeverity(str, Enum):
    """Threat severity levels."""
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class ThreatType(str, Enum):
    """Known threat vectors from provincial threat matrix."""
    VEHICLE_HIJACKING = "vehicle_hijacking"
    ARMED_ROBBERY = "armed_robbery"
    HOME_INVASION = "home_invasion"
    CABLE_THEFT = "cable_theft"
    INFRASTRUCTURE_SABOTAGE = "infrastructure_sabotage"
    PERIMETER_BREACH = "perimeter_breach"
    ARMED_ASSAULT = "armed_assault"
    PROPERTY_THEFT = "property_theft"
    VEHICLE_THEFT = "vehicle_theft"
    FORCED_ENTRY = "forced_entry"
    TRESPASSING = "trespassing"
    STOLEN_CARS = "stolen_cars"
    GENERAL_INTRUSION = "general_intrusion"


class SourceType(str, Enum):
    """Threat bulletin source types."""
    SAPS_ALERT = "saps_alert"
    COMMUNITY_REPORT = "community_report"
    MEDIA_BULLETIN = "media_bulletin"
    INCIDENT_LOG = "incident_log"
    INTEL_FEED = "intel_feed"
    MANUAL_ENTRY = "manual_entry"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ThreatLocation:
    """Geographic location of threat incident."""
    province: str
    city: Optional[str] = None
    area: Optional[str] = None
    coordinates: Optional[tuple[float, float]] = None  # (lat, lon)
    hotspot: Optional[str] = None

    def __post_init__(self):
        """Validate province is recognized."""
        valid_provinces = {
            "Gauteng", "Western Cape", "KwaZulu-Natal", "Eastern Cape",
            "Free State", "Mpumalanga", "Limpopo", "North West", "Northern Cape"
        }
        if self.province and self.province not in valid_provinces:
            raise ValueError(f"Unknown province: {self.province}")


@dataclass(frozen=True)
class TimeWindow:
    """Time window when threat occurred or is expected."""
    start_time: Optional[str] = None  # HH:MM format
    end_time: Optional[str] = None
    date: Optional[str] = None  # YYYY-MM-DD format
    description: Optional[str] = None  # e.g., "Morning Rush", "Evening Return"


@dataclass(frozen=True)
class TacticalVector:
    """Specific attack method or technique."""
    method: str
    tools_used: list[str] = field(default_factory=list)
    target_type: Optional[str] = None


@dataclass
class ThreatBulletin:
    """Parsed threat bulletin from unstructured source."""
    
    # Core identification
    bulletin_id: str
    source_type: SourceType
    threat_type: ThreatType
    severity: ThreatSeverity
    
    # Location and timing
    location: ThreatLocation
    time_window: Optional[TimeWindow] = None
    reported_at: Optional[datetime] = None
    
    # Threat details
    description: str = ""
    incident_count: int = 1
    tactical_vectors: list[TacticalVector] = field(default_factory=list)
    
    # Metadata and processing
    raw_text: Optional[str] = None
    source_url: Optional[str] = None
    confidence_score: float = 0.0  # 0.0 to 1.0
    parsed_at: datetime = field(default_factory=datetime.utcnow)
    llm_enhanced: bool = False
    llm_summary: Optional[str] = None
    
    # Additional context
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "bulletin_id": self.bulletin_id,
            "source_type": self.source_type.value,
            "threat_type": self.threat_type.value,
            "severity": self.severity.value,
            "location": {
                "province": self.location.province,
                "city": self.location.city,
                "area": self.location.area,
                "coordinates": self.location.coordinates,
                "hotspot": self.location.hotspot,
            },
            "time_window": {
                "start_time": self.time_window.start_time,
                "end_time": self.time_window.end_time,
                "date": self.time_window.date,
                "description": self.time_window.description,
            } if self.time_window else None,
            "description": self.description,
            "incident_count": self.incident_count,
            "tactical_vectors": [
                {
                    "method": tv.method,
                    "tools_used": tv.tools_used,
                    "target_type": tv.target_type,
                }
                for tv in self.tactical_vectors
            ],
            "reported_at": self.reported_at.isoformat() if self.reported_at else None,
            "parsed_at": self.parsed_at.isoformat(),
            "source_url": self.source_url,
            "confidence_score": self.confidence_score,
            "llm_enhanced": self.llm_enhanced,
            "llm_summary": self.llm_summary,
            "metadata": self.metadata,
        }


@dataclass(frozen=True)
class FrontalLobeBriefing:
    """Validated threat briefing ready for dispatch."""
    
    # Reference to source bulletin
    bulletin_id: str
    
    # Frontal Lobe decision context
    action: str  # "allow", "require_hitl", "deny"
    intent: str
    target: Optional[str] = None
    reason: str = ""
    risk_level: str = "low"
    requires_hitl: bool = False
    hitl_prompt: Optional[str] = None
    
    # Briefing content
    summary: str = ""
    tactical_assessment: str = ""
    recommended_response: str = ""
    alert_message: str = ""
    
    # Validation and routing
    validated: bool = True
    validation_errors: list[str] = field(default_factory=list)
    dispatch_routes: list[str] = field(default_factory=list)
    
    # Telemetry
    created_at: datetime = field(default_factory=datetime.utcnow)
    trace_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "bulletin_id": self.bulletin_id,
            "action": self.action,
            "intent": self.intent,
            "target": self.target,
            "reason": self.reason,
            "risk_level": self.risk_level,
            "requires_hitl": self.requires_hitl,
            "hitl_prompt": self.hitl_prompt,
            "summary": self.summary,
            "tactical_assessment": self.tactical_assessment,
            "recommended_response": self.recommended_response,
            "alert_message": self.alert_message,
            "validated": self.validated,
            "validation_errors": self.validation_errors,
            "dispatch_routes": self.dispatch_routes,
            "created_at": self.created_at.isoformat(),
            "trace_id": self.trace_id,
            "metadata": self.metadata,
        }
