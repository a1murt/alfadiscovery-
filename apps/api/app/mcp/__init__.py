"""The agentic layer: the demo's four capabilities as MCP tools.

Importing this package does not start a server. ``server.py`` builds the FastMCP
instance; ``python -m app.mcp`` runs it.
"""

from .server import build_server

__all__ = ["build_server"]
