"""Posición GNSS en la ventana: el diálogo enseña la última posición y al parar se guarda.

Usa la ventana real en modo offscreen y unos ajustes en un fichero temporal, para no
tocar los del banco.
"""

import os
import socket
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtCore = pytest.importorskip("PySide6.QtCore")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from ibis_bench.gnss import GnssEmitter, GnssFix, GnssSettings  # noqa: E402
from ibis_bench.ui import main_window  # noqa: E402
from ibis_bench.ui.gnss_dialog import GnssDialog  # noqa: E402


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    ini = str(tmp_path / "ibis-bench.ini")
    monkeypatch.setattr(
        main_window, "QSettings", lambda *_args: QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)
    )
    win = main_window.MainWindow()
    win.ini = ini
    yield win
    win.close()
    app.processEvents()


def _emit_from(win, fix: GnssFix) -> GnssSettings:
    """Una emisión real por 127.0.0.1 que se mueve deprisa (0,1 s por envío)."""
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("127.0.0.1", 0))
    port = receiver.getsockname()[1]
    receiver.close()
    settings = GnssSettings(fix, 0.1, "127.0.0.1", port)
    win._gnss_settings = settings
    win._gnss = GnssEmitter("127.0.0.1", settings)
    return settings


class FakeDialog:
    """El diálogo real, con sus 5 decimales, que se acepta sin tocar o con un cambio."""

    shown = None
    change = None

    def __init__(self, settings, parent=None):
        self._real = GnssDialog(settings)
        FakeDialog.shown = self._real.values()

    def exec(self):
        # Lo que haría el usuario con el diálogo abierto.
        if FakeDialog.change:
            FakeDialog.change(self._real)
        return QtWidgets.QDialog.DialogCode.Accepted

    def values(self):
        return self._real.values()


def test_stopping_saves_the_last_position_for_the_dialog_and_the_next_emission(window):
    _emit_from(window, GnssFix(52.37670, 9.74100, 100.0, 0.0, 7))
    time.sleep(0.6)
    window._stop_gnss()
    moved = window._gnss_settings.fix
    assert moved.latitude > 52.37670 + 0.0001
    saved = QtCore.QSettings(window.ini, QtCore.QSettings.Format.IniFormat)
    assert float(saved.value("gnss_lat")) == pytest.approx(moved.latitude)
    assert float(saved.value("gnss_lon")) == pytest.approx(moved.longitude)
    reopened = main_window._load_gnss(saved)
    assert reopened.fix.latitude == pytest.approx(moved.latitude)


def test_the_dialog_shows_the_live_position_and_an_untouched_accept_does_not_jump(window, monkeypatch):
    monkeypatch.setattr(main_window, "GnssDialog", FakeDialog)
    FakeDialog.change = None
    _emit_from(window, GnssFix(52.37670, 9.74100, 100.0, 0.0, 7))
    window.discovery.gnss_box.blockSignals(True)
    window.discovery.gnss_box.setChecked(True)
    window.discovery.gnss_box.blockSignals(False)
    time.sleep(0.6)
    emitter = window._gnss
    before = emitter.position()
    window._edit_gnss()
    assert FakeDialog.shown.fix.latitude == pytest.approx(before.latitude, abs=1e-5)
    assert FakeDialog.shown.fix.latitude != 52.37670
    assert window._gnss is emitter, "sin cambios no se reinicia la emisión"
    after = emitter.position()
    assert after.latitude >= before.latitude
    assert window._gnss_settings.fix.latitude != round(window._gnss_settings.fix.latitude, 5)


def test_changing_the_speed_in_the_dialog_restarts_from_the_live_position(window, monkeypatch):
    monkeypatch.setattr(main_window, "GnssDialog", FakeDialog)
    FakeDialog.change = lambda dialog: dialog.speed.setValue(20)
    _emit_from(window, GnssFix(52.37670, 9.74100, 100.0, 0.0, 7))
    window.discovery.gnss_box.blockSignals(True)
    window.discovery.gnss_box.setChecked(True)
    window.discovery.gnss_box.blockSignals(False)
    monkeypatch.setattr(window, "_sntp_ip", lambda: "127.0.0.1")
    time.sleep(0.6)
    old = window._gnss
    before = old.position()
    window._edit_gnss()
    assert window._gnss is not old
    restarted = window._gnss.settings.fix
    assert restarted.speed_kmh == 20.0
    assert restarted.latitude >= before.latitude
    assert restarted.latitude != round(restarted.latitude, 5), "sigue la posición exacta, no la redondeada"
    window._stop_gnss()
