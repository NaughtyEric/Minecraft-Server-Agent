"""Shared settings for desktop, interactive manager and headless service."""

import argparse
import os
import sys
from pathlib import Path

from app.agent.llm import ChatCompletionsClient
from app.config.settings import load_api_config
from ..application.controller import MinecraftController
from ..infrastructure.modrinth import LOADERS, Modrinth, mod_source
from .api import LocalAPI


def options(description: str) -> argparse.ArgumentParser:
    """Build the common flags without exposing API tokens on the command line."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("jar", type=Path, nargs="?", help="Server JAR (default: only JAR in ./minecraft)")
    parser.add_argument("--java", default="java")
    parser.add_argument("--memory", default="2G")
    parser.add_argument("--api-config", type=Path, help="UTF-8 model API configuration")
    parser.add_argument("--model", default="gpt-6-luna")
    parser.add_argument("--engine", choices=("auto", "simple", "langgraph"), default="auto")
    parser.add_argument("--mc-version", help="e.g. 1.21.11")
    parser.add_argument("--loader", choices=LOADERS)
    parser.add_argument("--port", type=int, help="Enable 127.0.0.1 API using MCAGENT_TOKEN")
    parser.add_argument("--allow-control", action="store_true", help="Enable bot start, stop, save and say")
    return parser


def settings(args: argparse.Namespace) -> tuple[Path, Modrinth | None, ChatCompletionsClient | None]:
    """Resolve trusted local configuration before starting interfaces."""
    jar = args.jar
    if jar is None:
        base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path.cwd()
        candidates = list((base / "minecraft").glob("*.jar"))
        if len(candidates) != 1:
            raise ValueError("请指定服务端 JAR，或在 minecraft/ 中放入唯一的服务端 JAR。")
        jar = candidates[0]
    if not jar.is_file():
        raise ValueError("找不到服务端 JAR。")
    if args.allow_control and args.port is None:
        raise ValueError("--allow-control 需要 --port。")
    if args.port is not None and not 1 <= args.port <= 65535:
        raise ValueError("端口必须在 1 至 65535 之间。")
    client = None
    if args.api_config:
        client = ChatCompletionsClient(*load_api_config(args.api_config), args.model)
    return jar.resolve(), mod_source(jar.name, args.mc_version, args.loader), client


def start_api(controller: MinecraftController, port: int | None, control: bool) -> LocalAPI | None:
    """Keep the loopback listener disabled unless configured."""
    if port is None:
        return None
    api = LocalAPI(controller, port, os.environ.get("MCAGENT_TOKEN", ""), control)
    api.start()
    return api
