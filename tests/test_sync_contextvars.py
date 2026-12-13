import asyncio
import concurrent.futures
import contextvars
import sys
import threading
import time
from collections.abc import Mapping

import pytest

from asgiref import sync
from asgiref.sync import ThreadSensitiveContext, async_to_sync, sync_to_async

foo: "contextvars.ContextVar[str]" = contextvars.ContextVar("foo")


@pytest.mark.asyncio
async def test_thread_sensitive_with_context_different():
    result_1 = {}
    result_2 = {}

    @sync_to_async
    def store_thread(result):
        result["thread"] = threading.current_thread()

    async def fn(result):
        async with ThreadSensitiveContext():
            await store_thread(result)

    # Run it (in true parallel!)
    await asyncio.wait(
        [asyncio.create_task(fn(result_1)), asyncio.create_task(fn(result_2))]
    )

    # They should not have run in the main thread, and on different threads
    assert result_1["thread"] != threading.current_thread()
    assert result_1["thread"] != result_2["thread"]


@pytest.mark.asyncio
async def test_sync_to_async_contextvars():
    """
    Tests to make sure that contextvars from the calling context are
    present in the called context, and that any changes in the called context
    are then propagated back to the calling context.
    """

    # Define sync function
    def sync_function():
        time.sleep(1)
        assert foo.get() == "bar"
        foo.set("baz")
        return 42

    # Ensure outermost detection works
    # Wrap it
    foo.set("bar")
    async_function = sync_to_async(sync_function)
    assert await async_function() == 42
    assert foo.get() == "baz"


@pytest.mark.asyncio
async def test_sync_to_async_contextvars_with_custom_context():
    """
    Passing a custom context to `sync_to_async` ensures that changes to context
    variables within the synchronous function are isolated to the provided
    context and do not affect the caller's context. Specifically, verifies that
    modifications to a context variable inside the sync function are reflected
    only in the custom context and not in the outer context.
    """

    def sync_function():
        time.sleep(1)
        assert foo.get() == "bar"
        foo.set("baz")
        return 42

    foo.set("bar")
    context = contextvars.copy_context()

    async_function = sync_to_async(sync_function, context=context)
    assert await async_function() == 42

    # Current context remains unchanged.
    assert foo.get() == "bar"

    # Custom context reflects the changes made within the sync function.
    assert context.get(foo) == "baz"


@pytest.mark.asyncio
@pytest.mark.skipif(sys.version_info < (3, 11), reason="requires python3.11")
async def test_sync_to_async_contextvars_with_custom_context_and_parallel_tasks():
    """
    Using a custom context with `sync_to_async` and asyncio tasks isolates
    contextvars changes, leaving the original context unchanged and reflecting
    all modifications in the custom context.
    """
    foo.set("")

    def sync_function():
        foo.set(foo.get() + "1")
        return 1

    async def async_function():
        foo.set(foo.get() + "1")
        return 1

    context = contextvars.copy_context()

    await asyncio.gather(
        sync_to_async(sync_function, context=context)(),
        sync_to_async(sync_function, context=context)(),
        asyncio.create_task(async_function(), context=context),
        asyncio.create_task(async_function(), context=context),
    )

    # Current context remains unchanged
    assert foo.get() == ""

    # Custom context reflects the changes made within all the gathered tasks.
    assert context.get(foo) == "1111"


def test_async_to_sync_contextvars():
    """
    Tests to make sure that contextvars from the calling context are
    present in the called context, and that any changes in the called context
    are then propagated back to the calling context.
    """

    # Define async function
    async def async_function():
        await asyncio.sleep(1)
        assert foo.get() == "bar"
        foo.set("baz")
        return 42

    # Ensure outermost detection works
    # Wrap it
    foo.set("bar")
    sync_function = async_to_sync(async_function)
    assert sync_function() == 42
    assert foo.get() == "baz"


@pytest.mark.asyncio
async def test_sync_to_async_contextvars_with_callable_with_context_attribute():
    """
    Tests that a callable object with a `context` attribute
    can be wrapped with `sync_to_async` without overwriting the `context` attribute
    and still returns the expected result.
    """

    # Define sync Callable
    class SyncCallable:
        def __init__(self):
            # Should not be copied to the SyncToAsync wrapper.
            self.context = ...

        def __call__(self):
            return 42

    async_function = sync_to_async(SyncCallable())
    assert async_function.context is None
    assert await async_function() == 42


class ConcurrentlyMutatedMapping(Mapping[str, int]):
    """Stands in for a WeakValueDictionary that is mutated while being iterated.

    ``Mapping.__eq__`` is implemented as ``dict(self) == dict(other)``, so any
    equality comparison iterates the mapping. A ``WeakValueDictionary`` shared
    across threads can raise from that iteration if another thread inserts a key
    or a weakref is reaped part-way through.
    """

    def __init__(self, data):
        self._data = dict(data)

    def __getitem__(self, key):
        return self._data[key]

    def __len__(self):
        return len(self._data)

    def __iter__(self):
        raise RuntimeError("dictionary changed size during iteration")


cache: "contextvars.ContextVar[ConcurrentlyMutatedMapping]" = contextvars.ContextVar(
    "cache"
)


@pytest.mark.asyncio
async def test_restore_context_does_not_compare_values_by_equality():
    """Restoring contextvars must not invoke third-party ``__eq__``."""

    def sync_function():
        # Replace the value with an equal-but-distinct object, as a library
        # rebuilding its cache would.
        cache.set(ConcurrentlyMutatedMapping({"a": 1}))

    cache.set(ConcurrentlyMutatedMapping({"a": 1}))
    await sync_to_async(sync_function)()


@pytest.mark.asyncio
@pytest.mark.parametrize("raises", [False, True])
async def test_async_to_sync_context_published_before_result(monkeypatch, raises):
    """
    Context changes made by the coroutine are visible to the sync caller, even
    if it wakes as soon as the result is set. Regression test for #620.
    """

    class SlowFuture(concurrent.futures.Future):
        # Hold the event loop thread just after it wakes the waiting sync
        # thread, so that thread always gets to run first.
        def set_result(self, result):
            super().set_result(result)
            time.sleep(0.05)

        def set_exception(self, exception):
            super().set_exception(exception)
            time.sleep(0.05)

    monkeypatch.setattr(sync, "Future", SlowFuture)

    async def async_function():
        foo.set("changed")
        if raises:
            raise ValueError("expected")

    def sync_function():
        # In a sync_to_async thread, so async_to_sync runs the coroutine back
        # on the outer event loop while this thread waits for the result.
        try:
            async_to_sync(async_function)()
        except ValueError:
            assert raises
        return foo.get()

    foo.set("initial")
    assert await sync_to_async(sync_function)() == "changed"
