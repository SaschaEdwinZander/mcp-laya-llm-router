"""YAML filesystem implementation of ConfigLoader."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

from laya_mcp.config_api.routing_config import ConfigLoader, RoutingConfig


def resolve_config_path(path: str | Path | None = None) -> Path:
    """Resolve routing.yaml path from explicit argument, env var, or defaults."""
    if path is not None:
        return Path(path)
    env_path = os.environ.get("ROUTING_CONFIG_PATH")
    if env_path:
        return Path(env_path)
    local_default = Path("config/routing.yaml")
    if local_default.is_file():
        return local_default
    return Path("/config/routing.yaml")


class YamlConfigLoader(ConfigLoader):
    """Loads and validates RoutingConfig from a YAML file on disk."""

    def load(self, path: str | Path | None = None) -> RoutingConfig:
        resolved = resolve_config_path(path)
        with resolved.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh)
        if not isinstance(raw, dict):
            raise ValueError(f"Routing config at {resolved} must be a YAML mapping")
        return RoutingConfig.model_validate(raw)


def load_routing_config(path: str | Path | None = None) -> RoutingConfig:
    """Load and validate the YAML routing configuration."""
    return YamlConfigLoader().load(path)
