from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from asgiref.compatibility import (
    double_to_single_callable,
    guarantee_single_callable,
    is_double_callable,
)
from asgiref.testing import ApplicationCommunicator
from asgiref.typing import (
    ASGI3Application,
    ASGIApplication,
    ASGIReceiveCallable,
    ASGISendCallable,
    Scope,
)


def double_application_function(scope: Any) -> Callable[[Any, Any], Awaitable[None]]:
    """
    A nested function based double-callable application.
    """

    async def inner(receive: Any, send: Any) -> None:
        message = await receive()
        await send({"scope": scope["value"], "message": message["value"]})

    return inner


class DoubleApplicationClass:
    """
    A classic class-based double-callable application.
    """

    def __init__(self, scope: Scope) -> None:
        pass

    async def __call__(
        self, receive: ASGIReceiveCallable, send: ASGISendCallable
    ) -> None:
        pass


class DoubleApplicationClassNestedFunction:
    """
    A function closure inside a class!
    """

    def __init__(self) -> None:
        pass

    def __call__(
        self, scope: Scope
    ) -> Callable[[ASGIReceiveCallable, ASGISendCallable], Awaitable[None]]:
        async def inner(receive: ASGIReceiveCallable, send: ASGISendCallable) -> None:
            pass

        return inner


async def single_application_function(
    scope: Scope, receive: ASGIReceiveCallable, send: ASGISendCallable
) -> None:
    """
    A single-function single-callable application
    """
    pass


class SingleApplicationClass:
    """
    A single-callable class (where you'd pass the class instance in,
    e.g. middleware)
    """

    def __init__(self) -> None:
        pass

    async def __call__(
        self, scope: Scope, receive: ASGIReceiveCallable, send: ASGISendCallable
    ) -> None:
        pass


def test_is_double_callable() -> None:
    """
    Tests that the signature matcher works as expected.
    """
    assert is_double_callable(double_application_function) is True
    assert is_double_callable(DoubleApplicationClass) is True
    assert is_double_callable(DoubleApplicationClassNestedFunction()) is True
    assert is_double_callable(single_application_function) is False
    assert is_double_callable(SingleApplicationClass()) is False


def test_double_to_single_signature() -> None:
    """
    Test that the new object passes a signature test.
    """
    assert (
        is_double_callable(double_to_single_callable(double_application_function))
        is False
    )


def test_guarantee_single_callable() -> None:
    """
    Tests that guarantee_single_callable handles double- and single-callable apps
    and narrows/returns ASGI3Application cleanly.
    """
    apps: list[ASGIApplication] = [
        DoubleApplicationClass,
        single_application_function,
        SingleApplicationClass(),
    ]
    for app in apps:
        single_app: ASGI3Application = guarantee_single_callable(app)
        assert is_double_callable(single_app) is False
        if is_double_callable(app):
            converted: ASGI3Application = double_to_single_callable(app)
            assert is_double_callable(converted) is False

    assert (
        is_double_callable(guarantee_single_callable(double_application_function))
        is False
    )
    assert (
        is_double_callable(
            guarantee_single_callable(DoubleApplicationClassNestedFunction())
        )
        is False
    )
    assert (
        guarantee_single_callable(single_application_function)
        is single_application_function
    )


@pytest.mark.asyncio
async def test_double_to_single_communicator() -> None:
    """
    Test that the new application works
    """
    new_app = double_to_single_callable(double_application_function)
    instance = ApplicationCommunicator(new_app, {"value": "woohoo"})
    await instance.send_input({"value": 42})
    assert await instance.receive_output() == {"scope": "woohoo", "message": 42}
