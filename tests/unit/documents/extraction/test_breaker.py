import asyncio

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.documents.extraction.breaker import BREAKER_KEY, ProviderBreaker, provider_breaker


class FakeRedis:
    """Redis double for the breaker keys."""

    def __init__(self, fail=False):
        self.fail = fail
        self.store = {}

    async def exists(self, key):
        if self.fail:
            raise RedisConnectionError("down")
        return int(key in self.store)

    async def set(self, key, value, ex=None):
        if self.fail:
            raise RedisConnectionError("down")
        self.store[key] = (value, ex)


class TestProviderBreaker:
    """The breaker is shared through Redis and never blocks calls when Redis is down."""

    def test_closed_until_tripped(self):
        client = FakeRedis()
        breaker = ProviderBreaker(client, open_seconds=300)

        async def go():
            before = await breaker.is_open()
            await breaker.trip("quota_or_billing: 429")
            return before, await breaker.is_open()

        assert asyncio.run(go()) == (False, True)
        assert client.store[BREAKER_KEY] == ("quota_or_billing: 429", 300)

    def test_redis_down_keeps_calls_going(self, caplog):
        breaker = ProviderBreaker(FakeRedis(fail=True))

        async def go():
            await breaker.trip("configuration: 403")
            return await breaker.is_open()

        assert asyncio.run(go()) is False
        assert "could not be opened" in caplog.text
        assert "could not be read" in caplog.text

    @pytest.mark.usefixtures("breaker")
    def test_one_breaker_per_event_loop(self):
        from app.documents.extraction import breaker as module

        async def get():
            return module.provider_breaker(), module.provider_breaker()

        first, same = asyncio.run(get())
        other, _ = asyncio.run(get())

        assert first is same
        assert first is not other
        assert provider_breaker is module.provider_breaker
