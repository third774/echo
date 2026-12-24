"""Standalone Echo ingress. Run with Hermes Python and an isolated Hermes home."""
import argparse
import asyncio
import os
from pathlib import Path
import signal


def settings(path):
    try:
        from ruamel.yaml import YAML
    except ImportError:
        from yaml import safe_load
    else:
        safe_load = YAML(typ="safe").load
    cfg = safe_load(path.read_text())
    if not isinstance(cfg, dict) or "receiver" in cfg or not all(
        cfg.get(field) for field in ("python", "model", "default_agent", "gateways")
    ):
        raise ValueError("Specify python, model, default_agent and gateways in sender.yaml")
    if not isinstance(cfg.setdefault("dry_run", True), bool):
        raise ValueError("dry_run must be a boolean")
    return cfg


async def serve(cfg):
    from gateway.config import PlatformConfig
    from gateway.platform_registry import platform_registry
    from hermes_cli.plugins import discover_plugins
    discover_plugins()
    entry = platform_registry.get("echo")
    if entry is None:
        raise RuntimeError("Install and enable Echo in the sender's isolated HERMES_HOME")
    adapter = entry.adapter_factory(PlatformConfig(enabled=True, extra=cfg))
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    await adapter.connect()
    try:
        mode = "dry run" if cfg["dry_run"] else "live"
        print(f"Echo {mode}: 127.0.0.1:{adapter.port}/index; {len(adapter.agents)} destinations", flush=True)
        await stop.wait()
    finally:
        await adapter.disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    if not os.environ.get("HERMES_HOME"):
        parser.error("Set HERMES_HOME to an isolated sender home")
    asyncio.run(serve(settings(args.config)))
