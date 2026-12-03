"""The JS bridge must not expose the native window to pywebview's scanner."""

import json
import threading
from types import SimpleNamespace

import pytest

import desktop_ui


def test_pywebview_injection_does_not_traverse_window(monkeypatch):
    util = pytest.importorskip("webview.util")

    class NativeWindow:
        @property
        def expensive_native_object(self):
            raise AssertionError("the bridge scanner must not inspect the native window")

    bridge = desktop_ui.DesktopBridge()
    bridge._window = NativeWindow()
    scripts = []
    window = SimpleNamespace(
        _js_api=bridge,
        _functions={},
        _expose_lock=threading.Lock(),
        events=SimpleNamespace(
            before_load=threading.Event(),
            _pywebviewready=threading.Event(),
            loaded=threading.Event(),
        ),
        run_js=scripts.append,
    )
    monkeypatch.setattr(util, "load_js_files", lambda *_: ("init", "%(functions)s"))

    util.inject_pywebview("edgechromium", window)

    assert window.events._pywebviewready.wait(3)
    assert json.loads(scripts[-1]) == [{"func": "set_theme", "params": ["theme"]}]
