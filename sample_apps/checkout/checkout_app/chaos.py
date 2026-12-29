"""Failure switches: extra latency and an error rate, changed at runtime through ``/chaos``.

They let local development trigger slow responses and failures on demand while traffic keeps
flowing. The routes exist only when ``CHAOS_ENABLED`` is set.
"""

from __future__ import annotations

import asyncio
import random

from fastapi import APIRouter
from pydantic import BaseModel, Field


class ChaosConfig(BaseModel):
    latency_ms: int = Field(0, ge=0, le=30_000, description="Delay added to each business request.")
    error_rate: float = Field(0.0, ge=0.0, le=1.0, description="Fraction of business requests that fail with a 500.")


class Chaos:
    def __init__(self) -> None:
        self.config = ChaosConfig()

    async def apply(self) -> bool:
        """Sleep for the configured latency, then return True if this request should fail."""
        config = self.config
        if config.latency_ms:
            await asyncio.sleep(config.latency_ms / 1000)
        # random() is in [0, 1), so a rate of 0 never fails and a rate of 1 always does.
        return random.random() < config.error_rate


def chaos_router(chaos: Chaos) -> APIRouter:
    router = APIRouter(prefix="/chaos", tags=["chaos (local only)"])

    @router.get("")
    def get_chaos() -> ChaosConfig:
        return chaos.config

    @router.post("")
    def set_chaos(config: ChaosConfig) -> ChaosConfig:
        """Replace the settings. Fields left out reset to 0, so `{}` turns chaos off."""
        chaos.config = config
        return chaos.config

    return router
