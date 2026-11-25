#!/usr/bin/env python3
"""
Practical example: Processing South Africa threat bulletins.

Demonstrates the complete workflow from raw threat text to FrontalLobe briefing.
"""

import json
import sys
sys.path.insert(0, '/workspaces/michael-ai-1.1')

from michael_ai import (
    parse_and_brief,
    ThreatBulletinParser,
    BriefingGenerator,
    SourceType,
)


def example_1_basic_parsing():
    """Example 1: Basic parsing of threat bulletins."""
    print("\n" + "="*70)
    print("EXAMPLE 1: Basic Threat Bulletin Parsing")
    print("="*70)
    
    parser = ThreatBulletinParser()
    
    # Raw threat bulletins from various sources
    bulletins = [
        {
            "text": (
                "SAPS ALERT - Johannesburg: "
                "Multiple vehicle hijackings reported in The Orchards area. "
                "Peak incidents during morning rush (6:00-9:00 AM). "
                "ECU tampering and signal jamming tactics identified. "
                "5 successful hijackings in past 48 hours."
            ),
            "province": "Gauteng",
            "source": SourceType.SAPS_ALERT,
        },
        {
            "text": (
                "Media Report - Cape Town: "
                "CRITICAL: Armed robberies surge in evening return period. "
                "Targeted attacks on high-value vehicles 18:00-21:00. "
                "3 armed suspects per incident."
            ),
            "province": "Western Cape",
            "source": SourceType.MEDIA_BULLETIN,
        },
        {
            "text": (
                "Community Alert - Durban: "
                "Rising Hill area experiencing home invasions. "
                "7 incidents reported this month. "
                "Tactical vectors: forced entry, perimeter breach, violence."
            ),
            "province": "KwaZulu-Natal",
            "source": SourceType.COMMUNITY_REPORT,
        },
    ]
    
    for i, bulletin_info in enumerate(bulletins, 1):
        bulletin = parser.parse(
            bulletin_info["text"],
            province=bulletin_info["province"],
            source_type=bulletin_info["source"],
        )
        
        print(f"\nBulletin {i}:")
        print(f"  Threat Type: {bulletin.threat_type.value.replace('_', ' ').title()}")
        print(f"  Severity: {bulletin.severity.value.upper()}")
        print(f"  Province: {bulletin.location.province}")
        print(f"  Confidence: {bulletin.confidence_score:.0%}")
        print(f"  Incidents: {bulletin.incident_count}")
        if bulletin.time_window:
            print(f"  Time Window: {bulletin.time_window.description}")
        print(f"  Tactical Vectors: {len(bulletin.tactical_vectors)}")


def example_2_end_to_end():
    """Example 2: End-to-end parsing and briefing generation."""
    print("\n" + "="*70)
    print("EXAMPLE 2: End-to-End Parsing & Briefing Generation")
    print("="*70)
    
    # Critical threat bulletin
    threat_text = (
        "🚨 CRITICAL INCIDENT ALERT 🚨\n"
        "Location: Johannesburg, Gauteng\n"
        "Type: Vehicle hijacking clusters\n"
        "Details: Multiple coordinated vehicle hijackings in The Orchards "
        "and surrounding areas. Peak activity during morning rush hours "
        "(6:00-9:00 AM) when residents commute. Criminals using sophisticated "
        "tactics including ECU tampering via OBD-II ports, signal jamming on "
        "vehicle key fobs, and driveway ambush techniques.\n"
        "Incidents: 5 successful hijackings in 48 hours\n"
        "Vehicles Targeted: High-value SUVs and luxury sedans\n"
        "Impact: Residents advised to avoid early morning solo commutes, "
        "use armed escorts, and implement vehicle immobilizer upgrades."
    )
    
    # Parse and generate briefing in one call
    briefing = parse_and_brief(
        text=threat_text,
        province="Gauteng",
        source_type=SourceType.SAPS_ALERT,
        enable_llm=False,  # Rules-only by default
    )
    
    print("\n📋 BRIEFING GENERATED:")
    print(f"\nBulletin ID: {briefing.bulletin_id}")
    print(f"Trace ID: {briefing.trace_id}")
    print(f"\n🎯 EXECUTIVE SUMMARY:")
    print(f"  {briefing.summary}")
    
    print(f"\n⚔️  TACTICAL ASSESSMENT:")
    print(f"  {briefing.tactical_assessment}")
    
    print(f"\n✅ RECOMMENDED RESPONSE:")
    print(f"  {briefing.recommended_response}")
    
    print(f"\n🚨 ALERT MESSAGE:")
    print(f"  {briefing.alert_message}")
    
    print(f"\n🔀 DISPATCH ROUTES:")
    for route in briefing.dispatch_routes:
        print(f"  → {route.replace('_', ' ').title()}")
    
    print(f"\n👤 HUMAN APPROVAL REQUIRED: {briefing.requires_hitl}")
    if briefing.requires_hitl and briefing.hitl_prompt:
        print(f"  Prompt: {briefing.hitl_prompt[:100]}...")
    
    print(f"\n✓ Validation Status: {'PASS' if briefing.validated else 'FAIL'}")
    if briefing.validation_errors:
        print(f"  Errors: {briefing.validation_errors}")


def example_3_batch_processing():
    """Example 3: Batch processing multiple threats."""
    print("\n" + "="*70)
    print("EXAMPLE 3: Batch Processing Multiple Threats")
    print("="*70)
    
    threats = [
        {
            "text": "Vehicle hijacking Johannesburg morning rush with signal jamming",
            "province": "Gauteng",
        },
        {
            "text": "Armed robbery evening Western Cape high-risk area",
            "province": "Western Cape",
        },
        {
            "text": "Cable theft infrastructure sabotage outage Mpumalanga",
            "province": "Mpumalanga",
        },
        {
            "text": "Home invasion Rising Hill area KwaZulu-Natal 3 incidents",
            "province": "KwaZulu-Natal",
        },
    ]
    
    generator = BriefingGenerator()
    briefings_summary = []
    
    for threat in threats:
        briefing = parse_and_brief(
            text=threat["text"],
            province=threat["province"],
            source_type=SourceType.INCIDENT_LOG,
            enable_llm=False,
        )
        
        briefings_summary.append({
            "province": threat["province"],
            "severity": briefing.risk_level.upper(),
            "action": briefing.action,
            "requires_hitl": briefing.requires_hitl,
            "routes": len(briefing.dispatch_routes),
        })
    
    # Display summary table
    print("\n📊 BATCH PROCESSING SUMMARY:")
    print(f"\n{'Province':<20} {'Severity':<12} {'Action':<12} {'HITL':<6} {'Routes':<8}")
    print("-" * 70)
    for summary in briefings_summary:
        print(
            f"{summary['province']:<20} "
            f"{summary['severity']:<12} "
            f"{summary['action']:<12} "
            f"{'✓' if summary['requires_hitl'] else '✗':<6} "
            f"{summary['routes']:<8}"
        )
    
    # Show telemetry
    print("\n📈 TELEMETRY:")
    for event in generator.get_telemetry()[:3]:  # Last 3 events
        print(f"  - {event['province']}: {event['severity']} {event['threat_type']}")


def example_4_serialization():
    """Example 4: JSON serialization for external systems."""
    print("\n" + "="*70)
    print("EXAMPLE 4: JSON Serialization")
    print("="*70)
    
    parser = ThreatBulletinParser()
    bulletin = parser.parse(
        "Vehicle hijacking in Johannesburg morning rush with ECU tampering",
        province="Gauteng",
    )
    
    briefing = parse_and_brief(
        text="Vehicle hijacking Johannesburg morning ECU tampering",
        province="Gauteng",
    )
    
    # Serialize bulletin
    bulletin_json = json.dumps(bulletin.to_dict(), indent=2, default=str)
    print("\n📋 BULLETIN JSON (excerpt):")
    print(bulletin_json[:500] + "\n...")
    
    # Serialize briefing
    briefing_json = json.dumps(briefing.to_dict(), indent=2, default=str)
    print("\n📋 BRIEFING JSON (excerpt):")
    print(briefing_json[:500] + "\n...")
    
    # Show full briefing structure
    print("\nBRIEFING KEYS:")
    for key in briefing.to_dict().keys():
        print(f"  - {key}")


def example_5_different_severity_levels():
    """Example 5: Handling different severity levels."""
    print("\n" + "="*70)
    print("EXAMPLE 5: Different Severity Levels")
    print("="*70)
    
    threats_by_severity = [
        ("CRITICAL: Active armed assault in progress", "critical"),
        ("High-priority: Armed robbery suspected", "high"),
        ("Incident report: Property theft", "medium"),
        ("Notice: Trespassing reported", "low"),
        ("Information: General security update", "info"),
    ]
    
    for threat_text, expected_severity in threats_by_severity:
        briefing = parse_and_brief(threat_text, province="Gauteng")
        
        status = "✓" if briefing.risk_level.lower() == expected_severity else "✗"
        print(
            f"\n{status} Input: {threat_text[:40]}..."
            f"\n   Risk Level: {briefing.risk_level}"
            f"\n   Requires HITL: {briefing.requires_hitl}"
        )


def main():
    """Run all examples."""
    print("\n" + "="*70)
    print("MICHAEL AI 1.1 - THREAT BULLETIN SYSTEM EXAMPLES")
    print("="*70)
    
    try:
        example_1_basic_parsing()
        example_2_end_to_end()
        example_3_batch_processing()
        example_4_serialization()
        example_5_different_severity_levels()
        
        print("\n" + "="*70)
        print("✅ ALL EXAMPLES COMPLETED SUCCESSFULLY")
        print("="*70 + "\n")
        
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
