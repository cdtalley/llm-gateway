"""``llm-gateway serve`` runs the API with the built-in mock providers or a TOML config."""

from __future__ import annotations

import argparse
import os

from llm_gateway.config import default_config, load_config


def build_app_from_env():
    """Uvicorn factory: reads ``LLM_GATEWAY_CONFIG`` if set, else uses the demo config."""
    from llm_gateway.app import create_app

    path = os.environ.get("LLM_GATEWAY_CONFIG")
    return create_app(load_config(path) if path else default_config())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="llm-gateway")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the gateway API")
    serve.add_argument("--config", help="path to a TOML config (default: built-in mock demo)")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)

    import uvicorn

    if args.config:
        os.environ["LLM_GATEWAY_CONFIG"] = args.config
    uvicorn.run(
        "llm_gateway.cli:build_app_from_env",
        factory=True,
        host=args.host,
        port=args.port,
        log_level="warning",
    )
    return 0
