"""FrontalLobe briefing generator: validation & routing for threat bulletins."""

import json
from datetime import datetime
from typing import Optional, Any, List
from uuid import uuid4

from .threat_schemas import ThreatBulletin, ThreatSeverity, FrontalLobeBriefing
from .llm_adapters import LLMAdapterRegistry, get_registry
from .frontal_lobe import FrontalLobe, FrontalLobeDecision, PolicyAction


class BriefingValidator:
    """Validates threat briefing against schema and policy."""

    def __init__(self, threat_data: Optional[dict[str, Any]] = None):
        """
        Initialize validator with threat intelligence data.
        
        Args:
            threat_data: Optional threat intelligence context (from provincial matrix)
        """
        self.threat_data = threat_data or {}

    def validate(self, bulletin: ThreatBulletin) -> tuple[bool, List[str]]:
        """
        Validate bulletin against schema and business rules.
        
        Returns:
            (is_valid, error_list)
        """
        errors = []

        # Required fields
        if not bulletin.bulletin_id:
            errors.append("Missing bulletin_id")
        if not bulletin.threat_type:
            errors.append("Missing threat_type")
        if not bulletin.location or not bulletin.location.province:
            errors.append("Missing province in location")
        if not bulletin.severity:
            errors.append("Missing severity")

        # Province validation
        valid_provinces = {
            "Gauteng", "Western Cape", "KwaZulu-Natal", "Eastern Cape",
            "Free State", "Mpumalanga", "Limpopo", "North West", "Northern Cape"
        }
        if bulletin.location and bulletin.location.province not in valid_provinces:
            errors.append(f"Invalid province: {bulletin.location.province}")

        # Confidence score validation
        if bulletin.confidence_score < 0.0 or bulletin.confidence_score > 1.0:
            errors.append("Confidence score must be between 0.0 and 1.0")

        # Severity cross-check with threat type
        # (Optional: raise LOW confidence if severity seems mismatched)
        if bulletin.severity == ThreatSeverity.CRITICAL and bulletin.confidence_score < 0.5:
            errors.append(
                f"CRITICAL severity marked but confidence is only {bulletin.confidence_score:.1%}"
            )

        return len(errors) == 0, errors


class BriefingGenerator:
    """
    Generates FrontalLobe briefings from threat bulletins.
    
    Workflow:
    1. Parse bulletin (rules-only)
    2. Optionally enrich with LLM
    3. Validate against schema
    4. Generate briefing with FrontalLobe decision
    5. Route to appropriate handlers
    """

    def __init__(
        self,
        frontal_lobe: Optional[FrontalLobe] = None,
        llm_registry: Optional[LLMAdapterRegistry] = None,
        validator: Optional[BriefingValidator] = None,
    ):
        """
        Initialize briefing generator.
        
        Args:
            frontal_lobe: FrontalLobe policy engine (created if None)
            llm_registry: LLM adapter registry (created if None)
            validator: Briefing validator (created if None)
        """
        self.frontal_lobe = frontal_lobe or FrontalLobe()
        self.llm_registry = llm_registry or get_registry()
        self.validator = validator or BriefingValidator()
        self.telemetry_log = []

    def generate(
        self,
        bulletin: ThreatBulletin,
        enable_llm_enrichment: bool = False,
        llm_adapter: Optional[str] = None,
        trace_id: Optional[str] = None,
    ) -> FrontalLobeBriefing:
        """
        Generate FrontalLobe briefing from threat bulletin.
        
        Args:
            bulletin: Parsed threat bulletin
            enable_llm_enrichment: Whether to enrich with LLM
            llm_adapter: Specific LLM adapter to use (or None for auto)
            trace_id: Trace ID for telemetry (auto-generated if None)
            
        Returns:
            FrontalLobeBriefing ready for dispatch
        """
        trace_id = trace_id or f"briefing-{uuid4().hex[:12]}"
        
        # Validate input
        is_valid, validation_errors = self.validator.validate(bulletin)
        
        # Optionally enrich with LLM
        if enable_llm_enrichment and bulletin.raw_text:
            llm_summary = self.llm_registry.summarize(bulletin, llm_adapter)
            if llm_summary:
                bulletin.llm_summary = llm_summary
                bulletin.llm_enhanced = True

        # Build threat intelligence intent
        threat_intent = self._build_threat_intent(bulletin)

        # Evaluate policy with FrontalLobe
        frontal_lobe_decision = self.frontal_lobe.evaluate(
            {
                "intent": threat_intent,
                "target": "threat_response",
                "bulletin": bulletin,
                "trace_id": trace_id,
            }
        )

        # Generate briefing
        briefing = self._create_briefing(
            bulletin,
            frontal_lobe_decision,
            is_valid,
            validation_errors,
            trace_id,
        )

        # Log telemetry
        self._log_telemetry(briefing, bulletin, llm_adapter)

        return briefing

    def _build_threat_intent(self, bulletin: ThreatBulletin) -> str:
        """Build threat intent string for FrontalLobe."""
        return (
            f"threat.{bulletin.threat_type.value}."
            f"{bulletin.severity.value}."
            f"{bulletin.location.province.lower().replace(' ', '_')}"
        )

    def _create_briefing(
        self,
        bulletin: ThreatBulletin,
        decision: FrontalLobeDecision,
        is_valid: bool,
        validation_errors: List[str],
        trace_id: str,
    ) -> FrontalLobeBriefing:
        """Create FrontalLobeBriefing from components."""
        
        # Map severity to risk level
        risk_levels = {
            ThreatSeverity.CRITICAL: "critical",
            ThreatSeverity.HIGH: "high",
            ThreatSeverity.MEDIUM: "medium",
            ThreatSeverity.LOW: "low",
            ThreatSeverity.INFO: "info",
        }

        # Generate actionable briefing content
        summary = self._generate_summary(bulletin)
        tactical_assessment = self._generate_tactical_assessment(bulletin)
        recommended_response = self._generate_recommended_response(bulletin)
        alert_message = self._generate_alert_message(bulletin)

        # Determine dispatch routes based on severity and location
        dispatch_routes = self._determine_dispatch_routes(bulletin)

        # Decide if HITL is required
        requires_hitl = (
            decision.action == PolicyAction.REQUIRE_HITL
            or bulletin.severity == ThreatSeverity.CRITICAL
        )
        
        hitl_prompt = None
        if requires_hitl:
            hitl_prompt = self._generate_hitl_prompt(bulletin, decision)

        briefing = FrontalLobeBriefing(
            bulletin_id=bulletin.bulletin_id,
            action=decision.action.value,
            intent=decision.intent,
            target=decision.target,
            reason=decision.reason,
            risk_level=risk_levels.get(bulletin.severity, "medium"),
            requires_hitl=requires_hitl,
            hitl_prompt=hitl_prompt,
            summary=summary,
            tactical_assessment=tactical_assessment,
            recommended_response=recommended_response,
            alert_message=alert_message,
            validated=is_valid,
            validation_errors=validation_errors,
            dispatch_routes=dispatch_routes,
            trace_id=trace_id,
            metadata={
                "confidence_score": bulletin.confidence_score,
                "llm_enhanced": bulletin.llm_enhanced,
                "source_type": bulletin.source_type.value,
                "threat_type": bulletin.threat_type.value,
                "province": bulletin.location.province,
                "incident_count": bulletin.incident_count,
            },
        )

        return briefing

    def _generate_summary(self, bulletin: ThreatBulletin) -> str:
        """Generate executive summary."""
        return (
            f"{bulletin.severity.value.upper()} THREAT: {bulletin.threat_type.value.replace('_', ' ').title()} "
            f"reported in {bulletin.location.province}. "
            f"Confidence: {bulletin.confidence_score:.0%}. "
            f"Incidents: {bulletin.incident_count}."
        )

    def _generate_tactical_assessment(self, bulletin: ThreatBulletin) -> str:
        """Generate tactical assessment."""
        if not bulletin.tactical_vectors:
            return "No specific tactical vectors identified."

        vectors_str = ", ".join([tv.method for tv in bulletin.tactical_vectors])
        return (
            f"Tactical vectors identified: {vectors_str}. "
            f"Time window: {self._format_time_window(bulletin.time_window)}. "
            f"Hotspot: {bulletin.location.hotspot or 'General area'}."
        )

    def _generate_recommended_response(self, bulletin: ThreatBulletin) -> str:
        """Generate recommended response based on severity and type."""
        severity = bulletin.severity
        threat_type = bulletin.threat_type.value

        responses = {
            ThreatSeverity.CRITICAL: (
                f"ACTIVATE IMMEDIATE RESPONSE: Dispatch emergency units to {bulletin.location.province}. "
                f"Alert all perimeter security systems. Notify police (10177). "
                f"Prepare tactical response for {threat_type}."
            ),
            ThreatSeverity.HIGH: (
                f"ELEVATED ALERT: Increase security posture in {bulletin.location.province}. "
                f"Position rapid response teams. Monitor for escalation. "
                f"Establish incident command for {threat_type}."
            ),
            ThreatSeverity.MEDIUM: (
                f"ALERT STATUS: Raise threat level in {bulletin.location.province}. "
                f"Brief security personnel on {threat_type}. "
                f"Prepare standard response protocols."
            ),
            ThreatSeverity.LOW: (
                f"NOTICE: Document incident in threat log. "
                f"Include in routine briefing. Standard monitoring for {threat_type}."
            ),
            ThreatSeverity.INFO: (
                f"FOR INFORMATION: Log in system. Standard situational awareness."
            ),
        }

        return responses.get(severity, "Standard response protocol.")

    def _generate_alert_message(self, bulletin: ThreatBulletin) -> str:
        """Generate dispatch alert message."""
        return (
            f"🚨 [{bulletin.severity.value.upper()}] {bulletin.threat_type.value.replace('_', ' ').title()} "
            f"@ {bulletin.location.province} | "
            f"Time: {self._format_time_window(bulletin.time_window)} | "
            f"Hotspot: {bulletin.location.hotspot or 'TBD'} | "
            f"Incidents: {bulletin.incident_count}"
        )

    def _format_time_window(self, time_window) -> str:
        """Format time window for display."""
        if not time_window:
            return "Unknown time"
        if time_window.description:
            if time_window.start_time:
                return f"{time_window.description} ({time_window.start_time}-{time_window.end_time})"
            return time_window.description
        if time_window.start_time:
            return f"{time_window.start_time}-{time_window.end_time}"
        return "Unknown time"

    def _determine_dispatch_routes(self, bulletin: ThreatBulletin) -> List[str]:
        """Determine which handlers should receive this briefing."""
        routes = []

        # Route based on severity
        if bulletin.severity == ThreatSeverity.CRITICAL:
            routes.extend(["police_emergency", "incident_command", "executive"])

        if bulletin.severity in (ThreatSeverity.CRITICAL, ThreatSeverity.HIGH):
            routes.extend(["field_teams", "tactical_response"])

        if bulletin.severity in (ThreatSeverity.MEDIUM, ThreatSeverity.LOW):
            routes.append("security_operations")

        # Route based on threat type
        if "hijacking" in bulletin.threat_type.value or "vehicle" in bulletin.threat_type.value:
            routes.append("vehicle_security")

        if "infrastructure" in bulletin.threat_type.value or "cable" in bulletin.threat_type.value:
            routes.append("infrastructure_protection")

        if "perimeter" in bulletin.threat_type.value or "home" in bulletin.threat_type.value:
            routes.append("perimeter_defense")

        # Remove duplicates and sort
        return sorted(list(set(routes)))

    def _generate_hitl_prompt(self, bulletin: ThreatBulletin, decision: FrontalLobeDecision) -> str:
        """Generate human-in-the-loop prompt."""
        return (
            f"CRITICAL THREAT - Requires Human Approval\n\n"
            f"Type: {bulletin.threat_type.value.replace('_', ' ').title()}\n"
            f"Severity: {bulletin.severity.value.upper()}\n"
            f"Location: {bulletin.location.province}"
            f"{f' - {bulletin.location.hotspot}' if bulletin.location.hotspot else ''}\n"
            f"Incidents: {bulletin.incident_count}\n"
            f"Confidence: {bulletin.confidence_score:.0%}\n\n"
            f"Policy Decision: {decision.reason}\n\n"
            f"Approve automated response? [YES/NO]"
        )

    def _log_telemetry(
        self,
        briefing: FrontalLobeBriefing,
        bulletin: ThreatBulletin,
        llm_adapter: Optional[str],
    ):
        """Log telemetry event."""
        event = {
            "timestamp": datetime.utcnow().isoformat(),
            "trace_id": briefing.trace_id,
            "bulletin_id": bulletin.bulletin_id,
            "threat_type": bulletin.threat_type.value,
            "severity": bulletin.severity.value,
            "province": bulletin.location.province,
            "action": briefing.action,
            "requires_hitl": briefing.requires_hitl,
            "llm_adapter_used": llm_adapter or "none",
            "llm_enhanced": bulletin.llm_enhanced,
            "confidence_score": bulletin.confidence_score,
            "validation_errors": len(briefing.validation_errors),
        }
        self.telemetry_log.append(event)

    def get_telemetry(self) -> List[dict]:
        """Get telemetry log."""
        return self.telemetry_log
