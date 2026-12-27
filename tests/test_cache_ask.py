"""TTLCache.ask: one question at a time, and a failure is an answer for a while too."""

import asyncio

import pytest

from app.cache import TTLCache


class Away(Exception):
    pass


def test_those_who_ask_together_get_one_answer_and_it_is_kept():
    async def run():
        cache, asked = TTLCache(), []

        async def question():
            asked.append(1)
            await asyncio.sleep(0.01)
            return ["a"]

        assert await asyncio.gather(*(cache.ask("k", 30, question, keep=Away) for _ in range(5))) == [["a"]] * 5
        assert await cache.ask("k", 30, question, keep=Away) == ["a"]
        assert len(asked) == 1

    asyncio.run(run())


def test_a_failure_is_kept_until_it_is_forgotten():
    async def run():
        cache, asked = TTLCache(), []

        async def question():
            asked.append(1)
            if len(asked) == 1:
                raise Away("no answer")
            return "back"

        for _ in range(3):
            with pytest.raises(Away):
                await cache.ask("k", 30, question, keep=Away)
        assert len(asked) == 1
        await cache.delete("k")
        assert await cache.ask("k", 30, question, keep=Away) == "back"

    asyncio.run(run())


def test_an_answer_from_before_a_change_isnt_kept():
    async def run():
        cache, now = TTLCache(), {"domains": "old"}

        async def question():
            seen = now["domains"]
            await asyncio.sleep(0.01)
            return seen

        slow = asyncio.create_task(cache.ask("k", 30, question, keep=Away))
        await asyncio.sleep(0)
        await asyncio.sleep(0.001)
        now["domains"] = "new"
        await cache.delete("k")
        assert await cache.ask("k", 30, question, keep=Away) == "new"
        await slow
        assert await cache.ask("k", 30, question, keep=Away) == "new"

    asyncio.run(run())


def test_one_who_gives_up_doesnt_end_the_question():
    async def run():
        cache, asked = TTLCache(), []

        async def question():
            asked.append(1)
            await asyncio.sleep(0.03)
            return "late"

        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.005):
                await cache.ask("k", 30, question, keep=Away)
        assert await cache.ask("k", 30, question, keep=Away) == "late"
        assert len(asked) == 1

    asyncio.run(run())
