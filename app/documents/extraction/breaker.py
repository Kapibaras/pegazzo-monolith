import asyncio
import weakref
from typing import Protocol

from redis import asyncio as redis_asyncio
from redis.exceptions import RedisError

from app.config.constants import ExtractionConfig
from app.config.variables import CELERY
from app.utils.logging_config import logger

BREAKER_KEY = "pegazzo:ai_provider:breaker"

_breakers: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, ProviderBreaker]" = weakref.WeakKeyDictionary()


class Breaker(Protocol):
    """Shared on/off switch for provider calls after a failure that affects every analysis."""

    async def is_open(self) -> bool:
        """Return whether provider calls are paused."""
        ...

    async def trip(self, reason: str) -> None:
        """Pause provider calls for the configured time."""
        ...


class ProviderBreaker:
    """Circuit breaker kept in Redis, so every API process stops calling the provider at once.

    Opened by a configuration, billing or daily quota failure; closes by itself when the key expires, and the next
    call tries the provider again. When Redis cannot be reached the breaker stays closed (calls go on).
    """

    def __init__(self, client: redis_asyncio.Redis, open_seconds: int = ExtractionConfig.BREAKER_OPEN_SECONDS):
        self.client = client
        self.open_seconds = open_seconds

    async def is_open(self) -> bool:
        """Return whether provider calls are paused."""
        try:
            return bool(await self.client.exists(BREAKER_KEY))
        except (RedisError, OSError) as ex:
            logger.warning("AI provider breaker could not be read, calls go on: %s", ex)
            return False

    async def trip(self, reason: str) -> None:
        """Pause provider calls for ``open_seconds``."""
        try:
            await self.client.set(BREAKER_KEY, reason, ex=self.open_seconds)
        except (RedisError, OSError) as ex:
            logger.warning("AI provider breaker could not be opened: %s", ex)
            return
        logger.error("AI provider breaker opened for %ds: %s", self.open_seconds, reason)


def provider_breaker() -> Breaker:
    """Return the breaker of the running event loop (a Redis client belongs to one loop)."""
    loop = asyncio.get_running_loop()
    breaker = _breakers.get(loop)
    if breaker is None:
        client = redis_asyncio.from_url(
            CELERY.BROKER_URL,
            socket_connect_timeout=ExtractionConfig.BREAKER_REDIS_TIMEOUT_SECONDS,
            socket_timeout=ExtractionConfig.BREAKER_REDIS_TIMEOUT_SECONDS,
        )
        breaker = ProviderBreaker(client)
        _breakers[loop] = breaker
    return breaker
