"""CLI launcher for Facebook Automation MCP Server.

Examples:
    # Remote Streamable HTTP (Gemini / Claude / ChatGPT apps)
    MCP_AUTH_TOKEN="your-secret" GITHUB_TOKEN="ghp_..." python -m mcp_server

    # Local stdio (Claude Desktop / Gemini CLI)
    python -m mcp_server --transport stdio
"""

from __future__ import annotations

import argparse
import os
import sys

from .server import build_http_app, create_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Facebook Automation MCP Server")
    parser.add_argument(
        "--transport",
        choices=["streamable-http", "stdio"],
        default=os.environ.get("MCP_TRANSPORT", "streamable-http"),
        help="Transport protocol (default: streamable-http for remote MCP apps).",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("HOST", "0.0.0.0"),
        help="Bind host for HTTP transport (default: 0.0.0.0).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8001")),
        help="Bind port for HTTP transport (default: $PORT or 8001).",
    )
    parser.add_argument(
        "--allow-unauthenticated",
        action="store_true",
        help="Allow HTTP requests without MCP_AUTH_TOKEN (only use behind an auth proxy).",
    )
    args = parser.parse_args(argv)

    if args.transport == "stdio":
        server = create_server()
        server.run(transport="stdio")
        return 0

    import uvicorn

    try:
        app = build_http_app(allow_unauthenticated=args.allow_unauthenticated)
    except RuntimeError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    print(
        f"Starting Facebook Automation MCP server on http://{args.host}:{args.port}/mcp "
        f"(health: /health)",
        flush=True,
    )
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=True, forwarded_allow_ips="*")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
