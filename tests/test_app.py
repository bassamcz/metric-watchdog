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


def test_setup_rejects_a_missing_column():
    f = {"source": {"type": "csv", "path": "data/daily.csv", "day_column": "day"}, "dimensions": "country",
         "metrics": [["order_count", "Orders", "A", "@a"]], "every": "60", "digest_hour": "7",
         "slack": "", "teams": "", "desktop": False, "demo": ""}
    try:
        app.try_source(app.form_to_cfg(f))
        raise AssertionError("should have failed")
    except ValueError as e:
        assert "order_count" in str(e)


def test_only_local_json_requests_get_through():
    import threading
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def status(method, host, ctype=None):
        c = HTTPConnection("127.0.0.1", port)
        c.request(method, "/api/test", body="{}", headers={"Host": host, **({"Content-Type": ctype} if ctype else {})})
        return c.getresponse().status

    assert status("GET", "evil.example") == 403  # DNS rebinding
    assert status("POST", "127.0.0.1", "text/plain") == 415  # another site's no-cors form post
    assert status("POST", "127.0.0.1", "application/json") == 200  # the setup page itself
    srv.shutdown()
