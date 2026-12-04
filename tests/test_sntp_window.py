"""El POLL de la hora elegido en la ventana llega al servidor SNTP y se recuerda."""

import os
import queue

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtCore = pytest.importorskip("PySide6.QtCore")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from ibis_bench.sntp import POLL_COPY, SntpServer  # noqa: E402
from ibis_bench.ui import main_window  # noqa: E402


def _ini(path):
    return QtCore.QSettings(path, QtCore.QSettings.Format.IniFormat)


def test_poll_choice_reaches_the_server_and_is_remembered(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    ini = str(tmp_path / "ibis-bench.ini")
    monkeypatch.setattr(main_window, "QSettings", lambda *_args: _ini(ini))
    # Un puerto libre en lugar del 123, que suele tener ocupado Windows.
    monkeypatch.setattr(
        main_window, "SntpServer", lambda _ip, _events, poll: SntpServer("127.0.0.1", queue.Queue(), 0, poll)
    )
    win = main_window.MainWindow()
    try:
        assert win.discovery.current_sntp_poll() == POLL_COPY
        win.discovery.set_sntp_poll(6)
        assert win._open_sntp("127.0.0.1")
        assert win._sntp_server.poll == 6
        win.discovery.set_sntp_poll(12)
        assert win._sntp_server.poll == 12
    finally:
        win.close()
    reopened = main_window.MainWindow()
    try:
        assert reopened.discovery.current_sntp_poll() == 12
    finally:
        reopened.close()
        app.processEvents()
