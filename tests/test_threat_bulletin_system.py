"""Comprehensive test suite for threat bulletin parser system."""

import pytest
from datetime import datetime
from michael_ai.investigation_room.threat_schemas import (
    ThreatBulletin,
    ThreatLocation,
    ThreatType,
    ThreatSeverity,
    TacticalVector,
    TimeWindow,
    SourceType,
    FrontalLobeBriefing,
)
from michael_ai.investigation_room.threat_parser import ThreatBulletinParser
from michael_ai.investigation_room.briefing_generator import (
    BriefingGenerator,
    BriefingValidator,
)
from michael_ai.investigation_room.llm_adapters import (
    QwenLLMAdapter,
    DeepSeekLLMAdapter,
    QueenLLMAdapter,
    LLMAdapterRegistry,
)


class TestThreatSchemas:
    """Test threat data structures."""

    def test_threat_location_valid_province(self):
        """Test valid province in location."""
        loc = ThreatLocation(province="Gauteng")
        assert loc.province == "Gauteng"

    def test_threat_location_invalid_province(self):
        """Test invalid province raises error."""
        with pytest.raises(ValueError, match="Unknown province"):
            ThreatLocation(province="InvalidProvince")

    def test_threat_bulletin_creation(self):
        """Test creating threat bulletin."""
        location = ThreatLocation(province="Gauteng", city="Johannesburg")
        bulletin = ThreatBulletin(
            bulletin_id="test-001",
            source_type=SourceType.SAPS_ALERT,
            threat_type=ThreatType.VEHICLE_HIJACKING,
            severity=ThreatSeverity.CRITICAL,
            location=location,
            description="Vehicle hijacking in Johannesburg",
        )
        assert bulletin.threat_type == ThreatType.VEHICLE_HIJACKING
        assert bulletin.severity == ThreatSeverity.CRITICAL

    def test_threat_bulletin_to_dict(self):
        """Test bulletin serialization."""
        location = ThreatLocation(province="Gauteng")
        bulletin = ThreatBulletin(
            bulletin_id="test-001",
            source_type=SourceType.SAPS_ALERT,
            threat_type=ThreatType.VEHICLE_HIJACKING,
            severity=ThreatSeverity.HIGH,
            location=location,
            description="Test",
        )
        bulletin_dict = bulletin.to_dict()
        assert bulletin_dict["bulletin_id"] == "test-001"
        assert bulletin_dict["threat_type"] == "vehicle_hijacking"
        assert bulletin_dict["severity"] == "high"

    def test_frontal_lobe_briefing_to_dict(self):
        """Test briefing serialization."""
        briefing = FrontalLobeBriefing(
            bulletin_id="test-001",
            action="allow",
            intent="threat.vehicle_hijacking.critical.gauteng",
            risk_level="critical",
            summary="Critical threat detected",
        )
        briefing_dict = briefing.to_dict()
        assert briefing_dict["bulletin_id"] == "test-001"
        assert briefing_dict["action"] == "allow"
        assert briefing_dict["risk_level"] == "critical"


class TestThreatParser:
    """Test deterministic threat bulletin parser."""

    @pytest.fixture
    def parser(self):
        return ThreatBulletinParser()

    def test_parse_vehicle_hijacking(self, parser):
        """Test parsing vehicle hijacking threat."""
        text = (
            "ALERT: Vehicle hijacking in Johannesburg. "
            "Multiple incidents reported at dawn driveway ambush. "
            "Signal jamming on key fobs detected."
        )
        bulletin = parser.parse(text, province="Gauteng")
        assert bulletin.threat_type == ThreatType.VEHICLE_HIJACKING
        assert bulletin.location.province == "Gauteng"
        assert bulletin.confidence_score > 0.5

    def test_parse_cable_theft(self, parser):
        """Test parsing cable theft threat."""
        text = (
            "Infrastructure sabotage alert: Cable theft in Western Cape. "
            "Power outage affecting 3 areas."
        )
        bulletin = parser.parse(text, province="Western Cape")
        assert bulletin.threat_type == ThreatType.CABLE_THEFT
        assert bulletin.location.province == "Western Cape"

    def test_parse_home_invasion(self, parser):
        """Test parsing home invasion threat."""
        text = (
            "CRITICAL: Multiple home invasions reported in KwaZulu-Natal. "
            "Rising Hill area affected. 5 incidents this week."
        )
        bulletin = parser.parse(text, province="KwaZulu-Natal")
        assert bulletin.threat_type == ThreatType.HOME_INVASION
        assert bulletin.severity == ThreatSeverity.CRITICAL
        assert bulletin.incident_count == 5

    def test_parse_severity_critical(self, parser):
        """Test severity extraction for critical."""
        text = "CRITICAL INCIDENT: Active armed assault in progress"
        bulletin = parser.parse(text)
        assert bulletin.severity == ThreatSeverity.CRITICAL

    def test_parse_severity_medium(self, parser):
        """Test default severity is medium."""
        text = "Report: Property theft in area"
        bulletin = parser.parse(text)
        assert bulletin.severity == ThreatSeverity.MEDIUM

    def test_parse_location_detection(self, parser):
        """Test automatic province detection."""
        text = "Hijacking alert in Cape Town area"
        bulletin = parser.parse(text)
        assert bulletin.location.province == "Western Cape"
        assert bulletin.location.hotspot == "Cape Town"

    def test_parse_time_window_morning_rush(self, parser):
        """Test morning rush time window detection."""
        text = "Vehicle hijacking during morning rush hours 6-9am"
        bulletin = parser.parse(text)
        assert bulletin.time_window is not None
        assert bulletin.time_window.start_time == "06:00"
        assert bulletin.time_window.end_time == "09:00"

    def test_parse_time_window_evening(self, parser):
        """Test evening time window detection."""
        text = "Home invasion during evening return 18:00-21:00"
        bulletin = parser.parse(text)
        assert bulletin.time_window is not None
        assert bulletin.time_window.start_time == "18:00"
        assert bulletin.time_window.end_time == "21:00"

    def test_parse_tactical_vectors(self, parser):
        """Test tactical vector extraction."""
        text = "Hijacking using gate forcing and ECU tampering techniques"
        bulletin = parser.parse(text)
        assert len(bulletin.tactical_vectors) > 0
        methods = [tv.method for tv in bulletin.tactical_vectors]
        assert any("gate" in m.lower() or "ecu" in m.lower() for m in methods)

    def test_parse_incident_count(self, parser):
        """Test incident count extraction."""
        text = "7 vehicle hijackings reported this month"
        bulletin = parser.parse(text)
        assert bulletin.incident_count == 7

    def test_parse_with_source_type(self, parser):
        """Test parsing with source type."""
        text = "Alert text"
        bulletin = parser.parse(text, source_type=SourceType.MEDIA_BULLETIN)
        assert bulletin.source_type == SourceType.MEDIA_BULLETIN

    def test_parse_with_url(self, parser):
        """Test parsing with source URL."""
        text = "Alert"
        url = "https://example.com/alert"
        bulletin = parser.parse(text, source_url=url)
        assert bulletin.source_url == url

    def test_parse_confidence_score(self, parser):
        """Test confidence score calculation."""
        text_high_confidence = "Vehicle hijacking with signal jamming on key fobs detected"
        bulletin_high = parser.parse(text_high_confidence)
        
        text_low_confidence = "Something happened"
        bulletin_low = parser.parse(text_low_confidence)
        
        assert bulletin_high.confidence_score > bulletin_low.confidence_score


class TestBriefingValidator:
    """Test briefing validation."""

    @pytest.fixture
    def validator(self):
        return BriefingValidator()

    def test_validate_valid_bulletin(self, validator):
        """Test validation of valid bulletin."""
        location = ThreatLocation(province="Gauteng")
        bulletin = ThreatBulletin(
            bulletin_id="test-001",
            source_type=SourceType.SAPS_ALERT,
            threat_type=ThreatType.VEHICLE_HIJACKING,
            severity=ThreatSeverity.HIGH,
            location=location,
            description="Test",
            confidence_score=0.75,
        )
        is_valid, errors = validator.validate(bulletin)
        assert is_valid
        assert len(errors) == 0

    def test_validate_missing_bulletin_id(self, validator):
        """Test validation fails for missing bulletin_id."""
        location = ThreatLocation(province="Gauteng")
        bulletin = ThreatBulletin(
            bulletin_id="",
            source_type=SourceType.SAPS_ALERT,
            threat_type=ThreatType.VEHICLE_HIJACKING,
            severity=ThreatSeverity.HIGH,
            location=location,
            description="Test",
        )
        is_valid, errors = validator.validate(bulletin)
        assert not is_valid
        assert any("bulletin_id" in e for e in errors)

    def test_validate_missing_province(self, validator):
        """Test validation fails for missing province."""
        location = ThreatLocation(province="")
        bulletin = ThreatBulletin(
            bulletin_id="test-001",
            source_type=SourceType.SAPS_ALERT,
            threat_type=ThreatType.VEHICLE_HIJACKING,
            severity=ThreatSeverity.HIGH,
            location=location,
            description="Test",
        )
        is_valid, errors = validator.validate(bulletin)
        assert not is_valid

    def test_validate_invalid_confidence_score(self, validator):
        """Test validation for invalid confidence score."""
        location = ThreatLocation(province="Gauteng")
        bulletin = ThreatBulletin(
            bulletin_id="test-001",
            source_type=SourceType.SAPS_ALERT,
            threat_type=ThreatType.VEHICLE_HIJACKING,
            severity=ThreatSeverity.HIGH,
            location=location,
            description="Test",
            confidence_score=1.5,  # Invalid
        )
        is_valid, errors = validator.validate(bulletin)
        assert not is_valid
        assert any("confidence" in e.lower() for e in errors)


class TestBriefingGenerator:
    """Test briefing generation and FrontalLobe integration."""

    @pytest.fixture
    def generator(self):
        return BriefingGenerator()

    @pytest.fixture
    def sample_bulletin(self):
        """Create sample threat bulletin."""
        location = ThreatLocation(province="Gauteng", city="Johannesburg", hotspot="The Orchards")
        return ThreatBulletin(
            bulletin_id="test-001",
            source_type=SourceType.SAPS_ALERT,
            threat_type=ThreatType.VEHICLE_HIJACKING,
            severity=ThreatSeverity.CRITICAL,
            location=location,
            description="Vehicle hijacking in The Orchards area",
            incident_count=3,
            confidence_score=0.85,
            raw_text="Multiple vehicle hijackings reported in The Orchards",
        )

    def test_generate_briefing(self, generator, sample_bulletin):
        """Test basic briefing generation."""
        briefing = generator.generate(sample_bulletin)
        assert briefing.bulletin_id == "test-001"
        assert briefing.action in ["allow", "require_hitl", "deny"]
        assert briefing.validated is True

    def test_briefing_critical_requires_hitl(self, generator, sample_bulletin):
        """Test that CRITICAL threats require HITL."""
        briefing = generator.generate(sample_bulletin)
        assert briefing.requires_hitl is True
        assert briefing.hitl_prompt is not None

    def test_briefing_summary_generation(self, generator, sample_bulletin):
        """Test summary generation."""
        briefing = generator.generate(sample_bulletin)
        assert len(briefing.summary) > 0
        assert "CRITICAL" in briefing.summary
        assert "vehicle" in briefing.summary.lower()

    def test_briefing_tactical_assessment(self, generator, sample_bulletin):
        """Test tactical assessment generation."""
        briefing = generator.generate(sample_bulletin)
        assert len(briefing.tactical_assessment) > 0

    def test_briefing_recommended_response(self, generator, sample_bulletin):
        """Test recommended response generation."""
        briefing = generator.generate(sample_bulletin)
        assert len(briefing.recommended_response) > 0
        assert "ACTIVATE" in briefing.recommended_response or "response" in briefing.recommended_response.lower()

    def test_briefing_dispatch_routes(self, generator, sample_bulletin):
        """Test dispatch routing."""
        briefing = generator.generate(sample_bulletin)
        assert len(briefing.dispatch_routes) > 0
        assert "police_emergency" in briefing.dispatch_routes or "incident_command" in briefing.dispatch_routes

    def test_briefing_telemetry_logging(self, generator, sample_bulletin):
        """Test telemetry logging."""
        briefing = generator.generate(sample_bulletin)
        telemetry = generator.get_telemetry()
        assert len(telemetry) > 0
        last_event = telemetry[-1]
        assert last_event["bulletin_id"] == "test-001"
        assert last_event["threat_type"] == "vehicle_hijacking"

    def test_generate_with_trace_id(self, generator, sample_bulletin):
        """Test generation with custom trace ID."""
        trace_id = "custom-trace-123"
        briefing = generator.generate(sample_bulletin, trace_id=trace_id)
        assert briefing.trace_id == trace_id

    def test_generate_different_severities(self, generator):
        """Test briefing for different severity levels."""
        location = ThreatLocation(province="Gauteng")
        
        for severity in [ThreatSeverity.CRITICAL, ThreatSeverity.HIGH, ThreatSeverity.MEDIUM, ThreatSeverity.LOW]:
            bulletin = ThreatBulletin(
                bulletin_id=f"test-{severity.value}",
                source_type=SourceType.SAPS_ALERT,
                threat_type=ThreatType.VEHICLE_HIJACKING,
                severity=severity,
                location=location,
                description="Test",
            )
            briefing = generator.generate(bulletin)
            assert briefing.risk_level == severity.value


class TestLLMAdapters:
    """Test LLM adapter framework."""

    def test_qwen_adapter_creation(self):
        """Test Qwen adapter creation."""
        adapter = QwenLLMAdapter(api_key="test-key")
        assert adapter.api_key == "test-key"

    def test_deepseek_adapter_creation(self):
        """Test DeepSeek adapter creation."""
        adapter = DeepSeekLLMAdapter(api_key="test-key")
        assert adapter.api_key == "test-key"

    def test_queen_adapter_creation(self):
        """Test Queen 1 LLM adapter creation."""
        adapter = QueenLLMAdapter(endpoint="http://localhost:8000")
        assert adapter.endpoint == "http://localhost:8000"

    def test_adapter_registry(self):
        """Test LLM adapter registry."""
        registry = LLMAdapterRegistry()
        qwen = QwenLLMAdapter()
        registry.register("qwen", qwen)
        
        retrieved = registry.get("qwen")
        assert retrieved is qwen

    def test_registry_available_adapters(self):
        """Test getting available adapters."""
        registry = LLMAdapterRegistry()
        qwen = QwenLLMAdapter()  # No API key, so not available
        registry.register("qwen", qwen)
        
        available = registry.get_available()
        # Should be empty or not include qwen since no API key
        assert isinstance(available, dict)


class TestEndToEndWorkflow:
    """Test complete workflow from parsing to briefing."""

    def test_full_workflow(self):
        """Test complete threat bulletin pipeline."""
        # 1. Parse
        parser = ThreatBulletinParser()
        raw_text = (
            "CRITICAL ALERT: Multiple vehicle hijackings in Johannesburg. "
            "Morning rush attacks during 6-9am driveway ambushes. "
            "5 incidents reported. Signal jamming detected."
        )
        bulletin = parser.parse(raw_text, province="Gauteng")
        
        # Validate parsing
        assert bulletin.threat_type == ThreatType.VEHICLE_HIJACKING
        assert bulletin.severity == ThreatSeverity.CRITICAL
        assert bulletin.location.province == "Gauteng"
        assert bulletin.incident_count == 5
        
        # 2. Validate
        validator = BriefingValidator()
        is_valid, errors = validator.validate(bulletin)
        assert is_valid
        
        # 3. Generate briefing
        generator = BriefingGenerator()
        briefing = generator.generate(bulletin)
        
        # Validate briefing
        assert briefing.bulletin_id == bulletin.bulletin_id
        assert briefing.requires_hitl is True
        assert len(briefing.dispatch_routes) > 0
        assert len(briefing.summary) > 0
        
        # 4. Verify telemetry
        telemetry = generator.get_telemetry()
        assert len(telemetry) > 0
        assert telemetry[-1]["severity"] == "critical"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
