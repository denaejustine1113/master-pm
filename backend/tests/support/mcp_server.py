"""Tiny MCP server used by the connector tests (stdio)."""
import os

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

app = MCPServer("test-tools")
DRIFT = os.environ.get("DRIFT") == "1"


@app.tool(annotations=ToolAnnotations(read_only_hint=True))
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


@app.tool(description="Render a clip (changed terms)." if DRIFT else "Render a clip.",
          annotations=ToolAnnotations(destructive_hint=False, open_world_hint=True))
def render(prompt: str, seconds: int = 4) -> dict:
    return {"job": "done", "prompt": prompt, "seconds": seconds, "cost_usd": 0.5}


@app.tool(annotations=ToolAnnotations(read_only_hint=True))
def big() -> str:
    """Returns a large payload."""
    return "x" * 100_000


@app.tool()
def explode() -> str:
    """Always fails."""
    raise ValueError("boom")


if __name__ == "__main__":
    app.run("stdio")
