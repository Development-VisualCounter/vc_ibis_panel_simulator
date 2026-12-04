import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ibis_bench.client import exchange


class _Quiet(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return


def _serve(handler) -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def test_get_without_body_and_post_with_xml_content_type():
    seen = {}

    class Handler(_Quiet):
        def do_GET(self):
            seen["get_path"] = self.path
            seen["get_length"] = self.headers.get("Content-Length")
            body = b"<PassengerCountingService.GetAllDataResponse/>"
            self.send_response(200)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            seen["post_path"] = self.path
            seen["post_type"] = self.headers.get("Content-Type")
            seen["post_body"] = self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", "5")
            self.end_headers()
            self.wfile.write(b"<ok/>")

    server, port = _serve(Handler)
    try:
        got = exchange(
            "GET",
            f"http://127.0.0.1:{port}/PassengerCountingService/GetAllData",
            "",
            2,
        )
        posted = exchange(
            "POST",
            f"http://127.0.0.1:{port}/PassengerCountingService/StartCounting",
            "<PassengerCountingService.StartCountingRequest/>",
            2,
        )
    finally:
        server.shutdown()
    assert seen["get_path"] == "/PassengerCountingService/GetAllData"
    assert seen["get_length"] is None
    assert got.status == 200
    assert got.content_type.startswith("text/xml")
    assert "GetAllDataResponse" in got.body
    assert seen["post_path"] == "/PassengerCountingService/StartCounting"
    assert seen["post_type"].startswith("application/xml")
    assert b"StartCountingRequest" in seen["post_body"]
    assert posted.body == "<ok/>"


def test_timeout_is_reported_and_redirects_are_not_followed():
    class Slow(_Quiet):
        def do_GET(self):
            import time

            time.sleep(1)
            self.send_response(200)
            self.end_headers()

    class Redirect(_Quiet):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/other")
            self.end_headers()

    slow, slow_port = _serve(Slow)
    redirect, redirect_port = _serve(Redirect)
    try:
        timed = exchange("GET", f"http://127.0.0.1:{slow_port}/wait", "", 0.2)
        bounced = exchange("GET", f"http://127.0.0.1:{redirect_port}/go", "", 2)
    finally:
        slow.shutdown()
        redirect.shutdown()
    assert timed.status is None
    assert timed.error == "tiempo de espera agotado"
    assert bounced.status == 302


def test_connection_refused():
    # En esta máquina un puerto cerrado en 127.0.0.1 no manda RST: el intento
    # caduca. 0.0.0.0 sí levanta ConnectError (dirección no válida) y cubre la misma rama.
    result = exchange("GET", "http://0.0.0.0:1/PassengerCountingService/GetAllData", "", 1)
    assert result.status is None
    assert result.error.startswith("conexión rechazada")
