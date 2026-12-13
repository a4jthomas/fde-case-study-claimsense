"""Launcher for the ClaimSense MCP server: ``python agent/run_mcp.py``.

Works from any folder, with no install and no PYTHONPATH, so a client config only needs this one path.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from claimsense_agent.mcp_server import main  # noqa: E402

raise SystemExit(main())
