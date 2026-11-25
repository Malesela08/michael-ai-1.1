"""Public API for threat bulletin system integration."""

from .investigation_room.threat_schemas import (
    ThreatBulletin,
    ThreatLocation,
    ThreatType,
    ThreatSeverity,
    TacticalVector,
    TimeWindow,
    SourceType,
    FrontalLobeBriefing,
)
from .investigation_room.threat_parser import ThreatBulletinParser
from .investigation_room.briefing_generator import BriefingGenerator, BriefingValidator
from .investigation_room.llm_adapters import (
    LLMAdapter,
    QwenLLMAdapter,
    DeepSeekLLMAdapter,
    QueenLLMAdapter,
    LLMAdapterRegistry,
    get_registry,
)

__all__ = [
    # Schemas
    "ThreatBulletin",
    "ThreatLocation",
    "ThreatType",
    "ThreatSeverity",
    "TacticalVector",
    "TimeWindow",
    "SourceType",
    "FrontalLobeBriefing",
    # Parser
    "ThreatBulletinParser",
    # Briefing
    "BriefingGenerator",
    "BriefingValidator",
    # LLM Adapters
    "LLMAdapter",
    "QwenLLMAdapter",
    "DeepSeekLLMAdapter",
    "QueenLLMAdapter",
    "LLMAdapterRegistry",
    "get_registry",
]


def parse_threat_bulletin(
    text: str,
    province: str = None,
    source_type: SourceType = SourceType.UNKNOWN,
    source_url: str = None,
) -> ThreatBulletin:
    """
    Quick parse function for threat bulletins.
    
    Args:
        text: Raw threat bulletin text
        province: Expected province (auto-detected if None)
        source_type: Type of bulletin source
        source_url: URL of bulletin source
        
    Returns:
        Parsed ThreatBulletin
    """
    parser = ThreatBulletinParser()
    return parser.parse(text, province=province, source_type=source_type, source_url=source_url)


def generate_briefing(
    bulletin: ThreatBulletin,
    enable_llm: bool = False,
    llm_adapter: str = None,
) -> FrontalLobeBriefing:
    """
    Quick briefing generation function.
    
    Args:
        bulletin: Parsed threat bulletin
        enable_llm: Whether to enable LLM enrichment
        llm_adapter: Specific LLM adapter to use
        
    Returns:
        FrontalLobe briefing ready for dispatch
    """
    generator = BriefingGenerator()
    return generator.generate(bulletin, enable_llm_enrichment=enable_llm, llm_adapter=llm_adapter)


def parse_and_brief(
    text: str,
    province: str = None,
    source_type: SourceType = SourceType.UNKNOWN,
    enable_llm: bool = False,
    llm_adapter: str = None,
) -> FrontalLobeBriefing:
    """
    End-to-end threat bulletin parsing and briefing generation.
    
    Args:
        text: Raw threat bulletin text
        province: Expected province (auto-detected if None)
        source_type: Type of bulletin source
        enable_llm: Whether to enable LLM enrichment
        llm_adapter: Specific LLM adapter to use
        
    Returns:
        FrontalLobe briefing ready for dispatch
    """
    bulletin = parse_threat_bulletin(text, province=province, source_type=source_type)
    return generate_briefing(bulletin, enable_llm=enable_llm, llm_adapter=llm_adapter)
