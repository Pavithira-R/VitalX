"""Discharge guide rules, tested over HTTP with a temporary database and no Gemini calls."""
import json
import os
import sys

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import auth
import database as db
import discharge_guide as dg
from appointments import validate_appointment

SUMMARY = {
    "follow_up": "Surgical clinic in 7-10 days.", "warnings": "Return for fever.",
    "medications_on_discharge": "Paracetamol 1 g", "disposition": "home",
    "follow_up_date": "2026-12-16", "follow_up_time": "08:30", "follow_up_clinic": "Surgical Clinic",
}
TEXT = {"next_steps": ["Go to the clinic in 7-10 days."], "warning_signs": ["Fever"]}
URL = "/api/patients/p1/guide"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    db.init_db()
    db.upsert_patient("p1", "Test Patient", "1", "ward-1", "DEMO", is_real=False)
    db.save_discharge_summary("p1", SUMMARY)
    app = FastAPI()
    app.include_router(dg.router)
    client = TestClient(app)
    client.user = {"sub": "u1", "full_name": "Dr Test", "role": "doctor", "ward_id": "ward-1"}
    app.dependency_overrides[auth.get_current_user] = lambda: client.user
    return client


def approve(client, **changes):
    body = {"language": "en", "text": TEXT, "source_revision": client.get(URL).json()["source_revision"]}
    return client.post(URL + "/approve", json={**body, **changes})


def printed(client, language="en"):
    return client.get(URL + "/print", params={"language": language})


def fake_gemini(monkeypatch):
    def generate(source, language):
        return dg.GuideDraft(language=language, english_meaning=[], next_steps=["Go in 14 days."],
                             warning_signs=["Fever"]), "fake-model"
    monkeypatch.setattr(dg, "generate_draft", generate)


def test_draft_needs_approval_before_print(client, monkeypatch):
    fake_gemini(monkeypatch)
    draft = client.post(URL + "/draft", json={"language": "en"}).json()
    assert draft["number_check"] == {"added": ["14"], "missing": ["10", "7"]}
    assert printed(client).status_code == 409
    assert approve(client, draft_id=draft["draft_id"]).status_code == 200
    guide = printed(client).json()
    assert guide["text"] == TEXT
    assert guide["source"]["follow_up_date"] == "2026-12-16"
    assert approve(client, draft_id=draft["draft_id"]).status_code == 409
    assert printed(client, "ta").status_code == 409


def test_manual_guide_works_without_gemini(client):
    assert client.post(URL + "/draft", json={"language": "si"}).status_code == 503
    assert approve(client, language="si").status_code == 200
    assert printed(client, "si").status_code == 200


def test_changed_record_needs_new_approval(client):
    old = client.get(URL).json()["source_revision"]
    assert approve(client).status_code == 200
    db.save_discharge_summary("p1", {**SUMMARY, "follow_up_time": "10:00"})
    assert printed(client).status_code == 409
    assert approve(client, source_revision=old).status_code == 409
    assert approve(client).status_code == 200
    assert printed(client).json()["source"]["follow_up_time"] == "10:00"


def test_missing_date_must_be_acknowledged(client):
    db.save_discharge_summary("p1", {**SUMMARY, "follow_up_date": ""})
    assert client.get(URL).json()["missing"] == ["follow_up_date"]
    assert approve(client).status_code == 422
    assert approve(client, acknowledge_missing=True).status_code == 200


def test_access_is_limited(client):
    client.user = {**client.user, "role": "nurse", "ward_id": "ward-2"}
    assert client.get(URL).status_code == 403
    client.user = {**client.user, "role": "reception"}
    assert printed(client).status_code == 403


def test_gemini_receives_only_instructions(client, monkeypatch):
    from google import genai
    calls = []

    class FakeClient:
        def __init__(self, **kwargs): self.interactions = self
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def create(self, **kwargs):
            calls.append(kwargs)
            if kwargs["model"] == "busy":
                raise RuntimeError("overloaded")
            text = {"lines": ["Go home", "Fever"]} if "lines" in json.loads(kwargs["input"]) \
                else {"next_steps": ["x"], "warning_signs": ["y"]}
            return type("R", (), {"output_text": json.dumps(text)})()

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(genai, "Client", FakeClient)
    monkeypatch.setenv("GEMINI_MODEL", "busy,ok")
    draft = client.post(URL + "/draft", json={"language": "ta"}).json()["draft"]
    assert draft["english_meaning"] == ["Go home", "Fever"]
    assert [c["model"] for c in calls] == ["busy", "ok", "busy", "ok"]
    assert json.loads(calls[-1]["input"]) == {"lines": ["x", "y"]}  # back-translation never sees the source
    for call in calls:
        assert call["store"] is False
        for private in ("Test Patient", "2026-12-16", "08:30", "Paracetamol"):
            assert private not in call["input"]


@pytest.mark.parametrize("value,code", [("Sinhala", "si"), (" TAMIL ", "ta"), ("English", "en"), ("", None), (None, None), ("French", None)])
def test_language_mapping(value, code):
    assert dg.normalize_language(value) == code


def test_appointment_validation():
    validate_appointment("2026-12-16", "08:30")
    validate_appointment("", None)
    for bad in (("2026-02-30", ""), ("16/12/2026", ""), ("", "25:00")):
        with pytest.raises(HTTPException):
            validate_appointment(*bad)
