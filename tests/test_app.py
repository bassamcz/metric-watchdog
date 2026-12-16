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
