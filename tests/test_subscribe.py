import queue
import urllib.request

from ibis_bench.model import Callback
from ibis_bench.subscribe import SubscriptionServer


def test_listener_queues_a_counting_post():
    events: queue.Queue[Callback] = queue.Queue()
    server = SubscriptionServer("127.0.0.1", 0, events)
    try:
        body = b"<AllData><CountingData><DoorID><Value>1</Value></DoorID></CountingData></AllData>"
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/PassengerCountingService/AllData",
            data=body,
            method="POST",
            headers={"Content-Type": "text/xml"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            assert response.status == 200
        callback = events.get(timeout=2)
    finally:
        server.close()
    assert callback.path == "/PassengerCountingService/AllData"
    assert "CountingData" in callback.body
    assert callback.content_type.startswith("text/xml")
