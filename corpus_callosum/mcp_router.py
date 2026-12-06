"""Centralized Model Context Protocol (MCP) & StackQL management."""
import logging

from triangle_bridge import CorpusCallosumBridge as TriangleBridge

logger = logging.getLogger("MCPRouter")

class MCPRouter:
    def __init__(self, edge_cloud_bridge=None):
        logger.info("🔌 [MCP Router] Initialized Model Context Protocol bridge.")
        self.mcp_servers = {}
        self.stackql_active = False
        self.edge_cloud_bridge = (
            edge_cloud_bridge if edge_cloud_bridge is not None else TriangleBridge()
        )

    def register_server(self, name: str, config: dict):
        self.mcp_servers[name] = config
        logger.info(f"Connected MCP Server: {name}")

    def execute_query(self, target: str, query: dict):
        logger.info(f"Handshaking with cloud for MCP/StackQL target: {target}")
        return self.edge_cloud_bridge.dispatch_handshake(
            "MichaelAI_Edge", target, "MCP_QUERY", {"query": query}
        )
