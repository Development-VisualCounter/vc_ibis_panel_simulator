"""Página del CIS simulado en la ventana: el editor de peticiones y su registro no se ven."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from ibis_bench.model import ServiceRecord  # noqa: E402
from test_gnss_window import window  # noqa: E402,F401


def test_the_request_editor_is_hidden_on_the_cis_page_and_back_on_a_device(window):  # noqa: F811
    window.show()
    assert not window.transcript.isHidden()
    window._show_cis_page()
    assert window.transcript.isHidden()
    record = ServiceRecord(
        "PassengerCountingService._ibisip_http._tcp.local.", "_ibisip_http._tcp.local.",
        "PassengerCountingService", "apc", "192.168.4.55", 8080,
        {"path": "/PassengerCountingService"}, True,
    )
    window._service_selected(record)
    assert window.stack.currentWidget() is window.apc_page
    assert not window.transcript.isHidden()


def test_the_window_fits_a_1080p_screen_on_the_cis_page(window):  # noqa: F811
    window.show()
    window._show_cis_page()
    window.resize(1280, 900)
    assert window.minimumSizeHint().height() <= 900
    assert window.height() <= 900
