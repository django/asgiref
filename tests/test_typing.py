from typing import get_args

from asgiref import typing as asgi_typing


def test_send_event_includes_pathsend_and_debug():
    send_events = get_args(asgi_typing.ASGISendEvent)

    assert asgi_typing.HTTPResponsePathsendEvent in send_events
    assert asgi_typing.HTTPResponseDebugEvent in send_events


def test_debug_event_is_exported():
    assert "HTTPResponseDebugEvent" in asgi_typing.__all__
