"""
Corpus Callosum: Centralized Intelligence & Tool Routing Bridge for Michael AI
Integrates Model Context Protocol (MCP) and StackQL infrastructure querying.
"""

import logging

from triangle_bridge import CorpusCallosumBridge as TriangleBridge

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("CorpusCallosum")

class CorpusCallosumBridge:
    def __init__(self, edge_cloud_bridge=None):
        self.mcp_bridges = {}
        self.stackql_active = False
        self.edge_cloud_bridge = (
            edge_cloud_bridge if edge_cloud_bridge is not None else TriangleBridge()
        )
        logger.info("🧠 [Corpus Callosum] Initializing central neural bridge...")

    def register_mcp_server(self, name: str, config: dict):
        """Register an MCP data bridge or tool provider."""
        self.mcp_bridges[name] = config
        logger.info(f"🔌 [Corpus Callosum] MCP Server registered: {name}")

    def initialize_stackql(self, connection_params: dict):
        """Initialize StackQL for infrastructure and cloud querying."""
        self.stackql_active = True
        logger.info("📊 [Corpus Callosum] StackQL infrastructure provider initialized.")

    def route_query(self, domain: str, query_payload: dict):
        """Unified entry point for all agent queries across vehicle, home, and infrastructure."""
        logger.info(f"⚡ [Corpus Callosum] Routing query from domain: {domain}")
        
        if domain == "infrastructure" and self.stackql_active:
            return self._execute_stackql_query(query_payload)
        elif domain in self.mcp_bridges:
            return self._execute_mcp_bridge(domain, query_payload)
        else:
            return {"status": "error", "message": f"Unknown or inactive routing target: {domain}"}

    def _execute_stackql_query(self, payload: dict):
        logger.info("Handshaking with cloud for StackQL infrastructure query...")
        return self.edge_cloud_bridge.dispatch_handshake(
            "MichaelAI_Edge", "infrastructure", "STACKQL_QUERY", {"query": payload}
        )

    def _execute_mcp_bridge(self, domain: str, payload: dict):
        logger.info(f"Handshaking with cloud for MCP bridge {domain}...")
        return self.edge_cloud_bridge.dispatch_handshake(
            "MichaelAI_Edge", domain, "MCP_QUERY", {"query": payload}
        )

# Global singleton instance for agents to use
corpus_callosum = CorpusCallosumBridge()
