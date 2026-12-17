import json

import app
import dashboard


def test_check_pushes_each_issue_once_and_serves_it_to_agents(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "STATE", str(tmp_path / "state.json"))
    monkeypatch.setattr(dashboard, "LOCAL", str(tmp_path / "none.yaml"))  # the committed config: demo on, every channel off
    app.check()
    app.check()  # a second scheduled check must not push the same issue again
    st = json.load(open(app.STATE))
    alerts = [o for o in st["outbox"] if o["kind"] == "alert"]
    assert len(alerts) == 1 and alerts[0]["text"].startswith("@jana")
    assert {c["status"] for c in alerts[0]["channels"]} == {"off"}  # nothing leaves the machine by default
    issues = [app.issue_json(a) for a in app.NOW["alerts"]]
    assert issues[0]["id"] == "2026-09-25" and issues[0]["cause_guess"] == "drop" and "prompt" in issues[0]


def test_a_missing_column_is_named_in_the_error():
    cfg = dashboard.load_config(local=False) | {"metrics": [{"column": "order_count"}]}
    dashboard.detector.METRICS = ["order_count"]
    try:
        dashboard.load_source(cfg)
        raise AssertionError("should have failed")
    except ValueError as e:
        assert "order_count" in str(e)
    finally:
        dashboard.load_config(local=False)


def test_each_chat_gets_the_shape_it_accepts():
    assert dashboard.payload("slack_webhook", "hi") == {"text": "hi"} == dashboard.payload("google_chat_webhook", "hi")
    card = dashboard.payload("teams_webhook", "hi")["attachments"][0]
    assert card["contentType"] == "application/vnd.microsoft.card.adaptive" and card["content"]["body"][0]["text"] == "hi"


def test_only_local_json_requests_get_through(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "STATE", str(tmp_path / "state.json"))
    monkeypatch.setattr(dashboard, "LOCAL", str(tmp_path / "none.yaml"))  # never push with a real local config
    import threading
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def status(method, host, ctype=None):
        c = HTTPConnection("127.0.0.1", port)
        c.request(method, "/api/check", body="{}", headers={"Host": host, **({"Content-Type": ctype} if ctype else {})})
        return c.getresponse().status

    assert status("GET", "evil.example") == 403  # DNS rebinding
    assert status("POST", "127.0.0.1", "text/plain") == 415  # another site's no-cors form post
    assert status("POST", "127.0.0.1", "application/json") == 200  # the setup page itself
    srv.shutdown()
