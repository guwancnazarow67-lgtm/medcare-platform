"""AI yordamchi: DEMO rejim, Claude API xatolari, shoshilinch holat, suhbat egasi, maxfiylik."""
import requests

from app.extensions import db
from app.models import AIConversation, AIMessage
from app.services import ai_service


class FakeResponse:
    def __init__(self, status=200, payload=None, bad_json=False):
        self.status_code, self._payload, self._bad = status, payload, bad_json

    def json(self):
        if self._bad:
            raise ValueError("JSON emas")
        return self._payload


def _send(client, text, cid=None):
    return client.post("/ai/send", json={"message": text, "conversation_id": cid})


def _enable_api(app, monkeypatch, fake):
    app.config["ANTHROPIC_API_KEY"] = "sk-ant-test-key-1234567890"
    monkeypatch.setattr(ai_service.requests, "post", fake)


def test_demo_mode_is_labelled_and_saved(app, world, patient_a):
    r = _send(patient_a, "boshim og'riyapti")
    data = r.get_json()
    assert r.status_code == 200 and data["source"] == "demo" and "DEMO" in data["source_label"]
    with app.app_context():
        msgs = AIMessage.query.order_by(AIMessage.id).all()
        assert [(m.role, m.source) for m in msgs] == [("user", None), ("assistant", "demo")]
    page = patient_a.get(f"/ai/?c={data['conversation_id']}").get_data(as_text=True)
    assert "DEMO rejim" in page


def test_emergency_is_immediate_even_with_api_enabled(app, world, patient_a, monkeypatch):
    def must_not_be_called(*a, **k):
        raise AssertionError("Shoshilinch holatda API'ga murojaat qilinmasligi kerak")
    _enable_api(app, monkeypatch, must_not_be_called)
    for text in ("ko'kragim qattiq og'riyapti", "ko‘krak og‘rig‘i bor", "nafas ololmayapman", "hushdan ketdi"):
        data = _send(patient_a, text).get_json()
        assert data["source"] == "emergency" and "103" in data["reply"]
    data = _send(patient_a, "o'zimni o'ldirmoqchiman").get_json()
    assert data["source"] == "emergency" and "103" in data["reply"]


def test_api_failures_fall_back_to_demo_without_crashing(app, world, patient_a, monkeypatch):
    def timeout(*a, **k):
        raise requests.Timeout()

    def conn_error(*a, **k):
        raise requests.ConnectionError("tarmoq yo'q")

    cases = [timeout, conn_error,
             lambda *a, **k: FakeResponse(500, {"error": {"type": "api_error"}}),
             lambda *a, **k: FakeResponse(401, {"error": {"type": "authentication_error"}}),
             lambda *a, **k: FakeResponse(200, bad_json=True),
             lambda *a, **k: FakeResponse(200, {"content": []}),
             lambda *a, **k: FakeResponse(200, {"content": [{"type": "tool_use"}]}),
             lambda *a, **k: FakeResponse(200, {"unexpected": True})]
    for fake in cases:
        _enable_api(app, monkeypatch, fake)
        r = _send(patient_a, "isitmam bor")
        assert r.status_code == 200, fake
        assert r.get_json()["source"] == "fallback"                      # haqiqiy AI deb ko'rsatilmaydi


def test_claude_success_marks_source_and_sanitizes_payload(app, world, patient_a, monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update(url=url, headers=headers, json=json, timeout=timeout)
        return FakeResponse(200, {"content": [{"type": "text", "text": "Terapevtga murojaat qiling."}]})

    _enable_api(app, monkeypatch, fake_post)
    data = _send(patient_a, "Telefonim +998 90 123 45 67, email ali@mail.uz. Boshim og'riyapti").get_json()
    assert data["source"] == "claude" and data["reply"] == "Terapevtga murojaat qiling."
    sent = captured["json"]["messages"]
    assert sent[0]["role"] == "user"
    assert "123 45 67" not in sent[0]["content"] and "ali@mail.uz" not in sent[0]["content"]      # shaxsiy ma'lumot ketmadi
    assert captured["timeout"] is not None                                                          # timeout berilgan
    assert captured["headers"]["x-api-key"] == "sk-ant-test-key-1234567890"


def test_long_history_never_starts_with_assistant_role(app, world, patient_a, monkeypatch):
    payloads = []

    def fake_post(url, headers=None, json=None, timeout=None):
        payloads.append(json["messages"])
        return FakeResponse(200, {"content": [{"type": "text", "text": "ok"}]})

    _enable_api(app, monkeypatch, fake_post)
    cid = None
    for i in range(8):
        data = _send(patient_a, f"savol {i}", cid).get_json()
        cid = data["conversation_id"]
    assert len(payloads) == 8 and all(p[0]["role"] == "user" for p in payloads)


def test_dosage_reply_gets_safety_note(app, world, patient_a, monkeypatch):
    _enable_api(app, monkeypatch, lambda *a, **k: FakeResponse(200, {"content": [{"type": "text", "text": "Paratsetamol 500 mg kuniga 3 marta ichasiz."}]}))
    reply = _send(patient_a, "isitmam bor").get_json()["reply"]
    assert "faqat shifokor yoki farmatsevt" in reply


def test_conversation_ownership_enforced(app, world, patient_a, patient_b):
    cid = _send(patient_a, "salom").get_json()["conversation_id"]
    assert _send(patient_b, "ruxsatsiz", cid).status_code == 404                # begona suhbatga yozib bo'lmaydi
    assert patient_b.get(f"/ai/?c={cid}").status_code == 404                    # ko'rib bo'lmaydi
    assert patient_b.post(f"/ai/{cid}/delete").status_code == 404               # o'chirib bo'lmaydi
    assert patient_b.post(f"/ai/{cid}/clear").status_code == 404
    with app.app_context():
        assert AIMessage.query.filter_by(conversation_id=cid).count() == 2
        assert db.session.get(AIConversation, cid) is not None


def test_invalid_conversation_ids_and_messages(app, world, patient_a):
    for bad in ("abc", {"x": 1}, [1], True, 99999, -1):
        assert _send(patient_a, "salom", bad).status_code == 404
    assert patient_a.post("/ai/send", json={"message": 123}).status_code == 400
    assert patient_a.post("/ai/send", json={"message": "   "}).status_code == 400
    assert patient_a.post("/ai/send", data="bu json emas", content_type="text/plain").status_code == 400
    assert patient_a.get("/ai/?c=abc").status_code in (200, 404)               # type=int bo'lmasa e'tiborsiz


def test_user_can_delete_own_chats(app, world, patient_a):
    cid = _send(patient_a, "salom").get_json()["conversation_id"]
    _send(patient_a, "yana", None)
    assert patient_a.post(f"/ai/{cid}/delete").status_code == 302
    assert patient_a.post("/ai/delete-all").status_code == 302
    with app.app_context():
        assert AIConversation.query.count() == 0 and AIMessage.query.count() == 0


def test_user_message_saved_before_api_call(app, world, patient_a, monkeypatch):
    """Tashqi API chaqirilayotganda database qulfi ushlanmasligi uchun foydalanuvchi xabari oldin commit qilinadi."""
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        with app.app_context():
            seen["count"] = AIMessage.query.count()          # boshqa sessiyadan ko'rinadi => commit qilingan
        return FakeResponse(200, {"content": [{"type": "text", "text": "ok"}]})

    _enable_api(app, monkeypatch, fake_post)
    _send(patient_a, "salom")
    assert seen["count"] == 1


def test_retention_purge_removes_only_old_conversations(app, world):
    from datetime import timedelta
    from app.models import utcnow
    with app.app_context():
        old, new = AIConversation(user_id=world["pat_a"], title="eski"), AIConversation(user_id=world["pat_a"], title="yangi")
        db.session.add_all([old, new])
        db.session.flush()
        db.session.add_all([AIMessage(conversation_id=old.id, role="user", content="x", created_at=utcnow() - timedelta(days=200)),
                            AIMessage(conversation_id=new.id, role="user", content="y")])
        db.session.commit()
        assert ai_service.purge_old_conversations(90) == 1
        assert [c.title for c in AIConversation.query.all()] == ["yangi"]
