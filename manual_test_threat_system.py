#!/usr/bin/env python3
"""Manual validation test for threat bulletin system (no pytest required)."""

import sys
sys.path.insert(0, '/workspaces/michael-ai-1.1')

from michael_ai.investigation_room.threat_schemas import (
    ThreatBulletin,
    ThreatLocation,
    ThreatType,
    ThreatSeverity,
    SourceType,
)
from michael_ai.investigation_room.threat_parser import ThreatBulletinParser
from michael_ai.investigation_room.briefing_generator import (
    BriefingGenerator,
    BriefingValidator,
)


def test_parser():
    """Test the parser."""
    print("\n" + "="*70)
    print("TEST 1: Threat Bulletin Parser")
    print("="*70)
    
    parser = ThreatBulletinParser()
    
    # Test case 1: Vehicle hijacking
    text1 = (
        "CRITICAL ALERT: Vehicle hijacking in Johannesburg. "
        "Morning rush attacks during 6-9am driveway ambushes. "
        "5 incidents reported. Signal jamming detected."
    )
    
    bulletin1 = parser.parse(text1, province="Gauteng")
    print(f"\n✓ Parsed vehicle hijacking:")
    print(f"  - Threat Type: {bulletin1.threat_type.value}")
    print(f"  - Severity: {bulletin1.severity.value}")
    print(f"  - Province: {bulletin1.location.province}")
    print(f"  - Incident Count: {bulletin1.incident_count}")
    print(f"  - Confidence Score: {bulletin1.confidence_score:.0%}")
    print(f"  - Time Window: {bulletin1.time_window.description if bulletin1.time_window else 'None'}")
    print(f"  - Tactical Vectors: {len(bulletin1.tactical_vectors)}")
    
    assert bulletin1.threat_type == ThreatType.VEHICLE_HIJACKING
    assert bulletin1.severity == ThreatSeverity.CRITICAL
    assert bulletin1.incident_count == 5
    assert bulletin1.time_window is not None
    
    # Test case 2: Cable theft
    text2 = "Infrastructure sabotage alert: Cable theft in Western Cape. Power outage affecting 3 areas."
    bulletin2 = parser.parse(text2)
    print(f"\n✓ Parsed cable theft:")
    print(f"  - Threat Type: {bulletin2.threat_type.value}")
    print(f"  - Severity: {bulletin2.severity.value}")
    print(f"  - Province: {bulletin2.location.province}")
    print(f"  - Hotspot: {bulletin2.location.hotspot}")
    
    assert bulletin2.threat_type == ThreatType.CABLE_THEFT
    assert bulletin2.location.province == "Western Cape"
    
    # Test case 3: Home invasion
    text3 = "CRITICAL: Multiple home invasions in KwaZulu-Natal Rising Hill area. 3 incidents."
    bulletin3 = parser.parse(text3)
    print(f"\n✓ Parsed home invasion:")
    print(f"  - Threat Type: {bulletin3.threat_type.value}")
    print(f"  - Severity: {bulletin3.severity.value}")
    print(f"  - Province: {bulletin3.location.province}")
    print(f"  - Hotspot: {bulletin3.location.hotspot}")
    
    assert bulletin3.threat_type == ThreatType.HOME_INVASION
    
    print("\n✓ Parser validation: ALL TESTS PASSED")


def test_validator():
    """Test the validator."""
    print("\n" + "="*70)
    print("TEST 2: Briefing Validator")
    print("="*70)
    
    validator = BriefingValidator()
    
    # Valid bulletin
    location = ThreatLocation(province="Gauteng")
    valid_bulletin = ThreatBulletin(
        bulletin_id="test-001",
        source_type=SourceType.SAPS_ALERT,
        threat_type=ThreatType.VEHICLE_HIJACKING,
        severity=ThreatSeverity.HIGH,
        location=location,
        description="Test",
        confidence_score=0.75,
    )
    
    is_valid, errors = validator.validate(valid_bulletin)
    print(f"\n✓ Valid bulletin validation:")
    print(f"  - Is Valid: {is_valid}")
    print(f"  - Errors: {errors if errors else 'None'}")
    assert is_valid
    assert len(errors) == 0
    
    # Invalid bulletin (missing bulletin_id)
    invalid_bulletin = ThreatBulletin(
        bulletin_id="",
        source_type=SourceType.SAPS_ALERT,
        threat_type=ThreatType.VEHICLE_HIJACKING,
        severity=ThreatSeverity.HIGH,
        location=location,
        description="Test",
    )
    
    is_valid2, errors2 = validator.validate(invalid_bulletin)
    print(f"\n✓ Invalid bulletin validation:")
    print(f"  - Is Valid: {is_valid2}")
    print(f"  - Errors: {len(errors2)} error(s)")
    assert not is_valid2
    assert len(errors2) > 0
    
    print("\n✓ Validator validation: ALL TESTS PASSED")


def test_briefing_generator():
    """Test the briefing generator."""
    print("\n" + "="*70)
    print("TEST 3: Briefing Generator")
    print("="*70)
    
    generator = BriefingGenerator()
    
    # Create sample critical threat
    location = ThreatLocation(
        province="Gauteng",
        city="Johannesburg",
        hotspot="The Orchards"
    )
    bulletin = ThreatBulletin(
        bulletin_id="test-threat-001",
        source_type=SourceType.SAPS_ALERT,
        threat_type=ThreatType.VEHICLE_HIJACKING,
        severity=ThreatSeverity.CRITICAL,
        location=location,
        description="Multiple vehicle hijackings in The Orchards",
        incident_count=3,
        confidence_score=0.85,
        raw_text="Multiple vehicle hijackings reported",
    )
    
    # Generate briefing
    briefing = generator.generate(bulletin)
    
    print(f"\n✓ Generated briefing:")
    print(f"  - Bulletin ID: {briefing.bulletin_id}")
    print(f"  - Action: {briefing.action}")
    print(f"  - Risk Level: {briefing.risk_level}")
    print(f"  - Requires HITL: {briefing.requires_hitl}")
    print(f"  - Validated: {briefing.validated}")
    print(f"  - Dispatch Routes: {len(briefing.dispatch_routes)} route(s)")
    print(f"  - Summary: {briefing.summary[:80]}...")
    
    assert briefing.bulletin_id == "test-threat-001"
    assert briefing.risk_level == "critical"
    assert briefing.requires_hitl is True
    assert len(briefing.dispatch_routes) > 0
    assert len(briefing.summary) > 0
    assert len(briefing.recommended_response) > 0
    
    # Check telemetry
    telemetry = generator.get_telemetry()
    print(f"\n✓ Telemetry logged:")
    print(f"  - Events logged: {len(telemetry)}")
    if telemetry:
        event = telemetry[-1]
        print(f"  - Threat Type: {event['threat_type']}")
        print(f"  - Severity: {event['severity']}")
        print(f"  - Province: {event['province']}")
        print(f"  - Action: {event['action']}")
    
    print("\n✓ Briefing Generator validation: ALL TESTS PASSED")


def test_end_to_end():
    """Test complete workflow."""
    print("\n" + "="*70)
    print("TEST 4: End-to-End Workflow")
    print("="*70)
    
    # 1. Parse
    parser = ThreatBulletinParser()
    raw_text = (
        "CRITICAL ALERT: Armed robbery in Durban city centre. "
        "Evening return period 18:00-21:00. High-risk area. "
        "2 incidents reported."
    )
    
    bulletin = parser.parse(raw_text, province="KwaZulu-Natal")
    print(f"\n✓ Step 1 - Parsed bulletin:")
    print(f"  - ID: {bulletin.bulletin_id}")
    print(f"  - Type: {bulletin.threat_type.value}")
    print(f"  - Severity: {bulletin.severity.value}")
    
    # 2. Validate
    validator = BriefingValidator()
    is_valid, errors = validator.validate(bulletin)
    print(f"\n✓ Step 2 - Validated:")
    print(f"  - Valid: {is_valid}")
    print(f"  - Errors: {len(errors)}")
    
    # 3. Generate briefing
    generator = BriefingGenerator()
    briefing = generator.generate(bulletin)
    print(f"\n✓ Step 3 - Generated briefing:")
    print(f"  - Action: {briefing.action}")
    print(f"  - Risk Level: {briefing.risk_level}")
    print(f"  - Routes: {', '.join(briefing.dispatch_routes)}")
    
    # 4. Verify output
    assert len(briefing.summary) > 0
    assert len(briefing.tactical_assessment) > 0
    assert len(briefing.recommended_response) > 0
    
    print("\n✓ End-to-End validation: ALL TESTS PASSED")


def test_serialization():
    """Test JSON serialization."""
    print("\n" + "="*70)
    print("TEST 5: JSON Serialization")
    print("="*70)
    
    parser = ThreatBulletinParser()
    bulletin = parser.parse(
        "Vehicle hijacking in Johannesburg morning rush",
        province="Gauteng"
    )
    
    # Bulletin to dict
    bulletin_dict = bulletin.to_dict()
    print(f"\n✓ Bulletin serialization:")
    print(f"  - Keys: {list(bulletin_dict.keys())[:5]}...")
    print(f"  - Threat Type: {bulletin_dict['threat_type']}")
    print(f"  - Severity: {bulletin_dict['severity']}")
    print(f"  - Province: {bulletin_dict['location']['province']}")
    
    # Briefing to dict
    generator = BriefingGenerator()
    briefing = generator.generate(bulletin)
    briefing_dict = briefing.to_dict()
    print(f"\n✓ Briefing serialization:")
    print(f"  - Keys: {list(briefing_dict.keys())[:5]}...")
    print(f"  - Action: {briefing_dict['action']}")
    print(f"  - Risk Level: {briefing_dict['risk_level']}")
    print(f"  - Requires HITL: {briefing_dict['requires_hitl']}")
    
    print("\n✓ Serialization validation: ALL TESTS PASSED")


if __name__ == "__main__":
    try:
        test_parser()
        test_validator()
        test_briefing_generator()
        test_end_to_end()
        test_serialization()
        
        print("\n" + "="*70)
        print("✅ ALL TESTS PASSED - System is fully functional!")
        print("="*70)
        sys.exit(0)
        
    except AssertionError as e:
        print(f"\n❌ TEST FAILED: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
