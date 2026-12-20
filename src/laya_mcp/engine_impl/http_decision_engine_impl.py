"""Async HTTP implementation of DecisionEngine talking to laya-serve."""

from __future__ import annotations

import time
from typing import Any

import httpx

from laya_mcp.engine_api.decision_engine import DecisionEngine, EngineHealth


class HttpDecisionEngine(DecisionEngine):
    """Thin async HTTP client talking to laya-serve (/v1/systemone and /health)."""

    def __init__(
        self,
        base_url: str = "http://laya-engine:8000",
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )

    async def decide(
        self,
        state: Any,
        questions: dict[str, Any],
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "state": state,
            "questions": questions,
        }
        if model is not None:
            payload["model"] = model
        response = await self._client.post("/v1/systemone", json=payload)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Decision Engine returned non-object JSON payload")
        return data

    async def health(self) -> EngineHealth:
        started = time.perf_counter()
        try:
            response = await self._client.get("/health")
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict):
                return EngineHealth(
                    ready=False,
                    status="error",
                    loaded_models=[],
                    device=None,
                    latency_ms=latency_ms,
                    error="Health endpoint returned non-object JSON",
                )
            status = str(body.get("status", "unknown"))
            loaded_raw = body.get("loaded", [])
            loaded_models = [str(m) for m in loaded_raw] if isinstance(loaded_raw, list) else []
            device_raw = body.get("device")
            device = str(device_raw) if device_raw is not None else None
            ready = status.lower() == "ok" and (len(loaded_models) > 0 or "loaded" not in body)
            return EngineHealth(
                ready=ready,
                status=status,
                loaded_models=loaded_models,
                device=device,
                latency_ms=latency_ms,
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return EngineHealth(
                ready=False,
                status="unreachable",
                loaded_models=[],
                device=None,
                latency_ms=latency_ms,
                error=str(exc),
            )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
