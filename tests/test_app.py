import base64
import re
from types import SimpleNamespace

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

import main
from rate_limit import RateLimiter


class FakeStream:
    def __init__(self, tokens, finish_reason):
        self.tokens = tokens
        self.finish_reason = finish_reason

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def __aiter__(self):
        for token in self.tokens:
            delta = SimpleNamespace(content=token)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=None)])
        # The last chunk has no text, only the reason the reply ended.
        end = SimpleNamespace(delta=SimpleNamespace(content=None), finish_reason=self.finish_reason)
        yield SimpleNamespace(choices=[end])


class FakeOpenAI:
    def __init__(self):
        self.tokens = ["D", "aff", "od", "ils", " love", " sun", ".\n\n", "1", "."]
        self.finish_reason = "stop"
        self.error = None
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.reply))
        self.images = SimpleNamespace(generate=self.image)

    async def reply(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return FakeStream(self.tokens, self.finish_reason)

    async def image(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return SimpleNamespace(data=[SimpleNamespace(b64_json="QUJD")])


@pytest.fixture
def openai(monkeypatch):
    fake = FakeOpenAI()
    monkeypatch.setattr(main, "_client", fake)
    monkeypatch.setattr(main, "chat_limiter", RateLimiter(100, 1000, 1000))
    monkeypatch.setattr(main, "photo_limiter", RateLimiter(100, 1000, 1000))
    monkeypatch.setattr(main, "image_limiter", RateLimiter(100, 1000, 1000))
    return fake


@pytest.fixture
def client(openai):
    return TestClient(main.app)


JPEG = b"\xff\xd8\xff photo"


def ask(ws, text, photo=None):
    """Send a message and return (reply text, final event)."""
    if photo is not None:
        ws.send_bytes(photo)
    ws.send_text(text)
    reply = ""
    while (event := ws.receive_json())["type"] == "delta":
        reply += event["text"]
    return reply, event


def contents(request):
    return [m["content"] for m in request["messages"][1:]]


def test_reply_keeps_exact_spacing(client):
    with client.websocket_connect("/ws") as ws:
        assert ask(ws, "hi") == ("Daffodils love sun.\n\n1.", {"type": "done"})


def test_visitors_do_not_share_a_conversation(client, openai):
    with client.websocket_connect("/ws") as alice, client.websocket_connect("/ws") as bob:
        ask(alice, "alice secret")
        ask(bob, "bob question")
    assert contents(openai.requests[-1]) == ["bob question"]
    assert "alice secret" not in client.get("/").text


def test_bot_remembers_its_own_replies(client, openai):
    with client.websocket_connect("/ws") as ws:
        ask(ws, "first")
        ask(ws, "second")
    assert contents(openai.requests[-1]) == ["first", "Daffodils love sun.\n\n1.", "second"]


def test_history_is_capped(client, openai):
    with client.websocket_connect("/ws") as ws:
        for i in range(main.MAX_HISTORY_MESSAGES):
            ask(ws, f"q{i}")
    assert len(contents(openai.requests[-1])) == main.MAX_HISTORY_MESSAGES + 1


def test_chat_error_hides_details_and_chat_recovers(client, openai):
    with client.websocket_connect("/ws") as ws:
        openai.error = RuntimeError("secret detail")
        assert ask(ws, "fails") == ("", {"type": "error", "text": main.FAILED_MESSAGE})
        openai.error = None
        assert ask(ws, "works")[1] == {"type": "done"}
    assert contents(openai.requests[-1]) == ["works"]


def test_cut_off_reply_is_explained_and_can_continue(client, openai):
    with client.websocket_connect("/ws") as ws:
        openai.finish_reason = "length"
        reply, event = ask(ws, "long guide")
        assert event == {"type": "done", "note": main.CUT_OFF_MESSAGE}
        openai.finish_reason = "stop"
        assert ask(ws, "continue")[1] == {"type": "done"}
    assert contents(openai.requests[-1]) == ["long guide", reply, "continue"]


def test_long_message_is_rejected(client, openai):
    with client.websocket_connect("/ws") as ws:
        _, event = ask(ws, "x" * (main.MAX_INPUT_CHARS + 1))
    assert event == {"type": "error", "text": main.TOO_LONG_MESSAGE}
    assert openai.requests == []


def test_chat_is_rate_limited(client, openai, monkeypatch):
    monkeypatch.setattr(main, "chat_limiter", RateLimiter(1, 1000, 1000))
    with client.websocket_connect("/ws") as ws:
        ask(ws, "one")
        assert ask(ws, "two")[1] == {"type": "error", "text": main.BUSY_MESSAGE}
    assert len(openai.requests) == 1


def photo_content(question, photo=JPEG):
    url = f"data:image/jpeg;base64,{base64.b64encode(photo).decode()}"
    return [{"type": "text", "text": question}, {"type": "image_url", "image_url": {"url": url}}]


def test_photo_is_sent_and_remembered(client, openai):
    with client.websocket_connect("/ws") as ws:
        reply, event = ask(ws, "why yellow?", JPEG)
        assert event == {"type": "done"}
        ask(ws, "how much water?")
    assert contents(openai.requests[-1]) == [photo_content("why yellow?"), reply, "how much water?"]


@pytest.mark.parametrize("text", ["", " "])  # The page sends a space
def test_photo_without_text_asks_what_is_wrong(client, openai, text):
    with client.websocket_connect("/ws") as ws:
        ask(ws, text, JPEG)
    assert contents(openai.requests[-1]) == [photo_content(main.PHOTO_QUESTION)]


def test_only_the_latest_photo_is_kept(client, openai):
    with client.websocket_connect("/ws") as ws:
        reply, _ = ask(ws, "first", JPEG)
        ask(ws, "second", JPEG + b"2")
    assert contents(openai.requests[-1]) == [
        "first (earlier photo removed)",
        reply,
        photo_content("second", JPEG + b"2"),
    ]


@pytest.mark.parametrize("photo", [b"", b"not a photo", JPEG + b"x" * main.MAX_PHOTO_BYTES])
def test_bad_photo_is_rejected_and_forgotten(client, openai, photo):
    with client.websocket_connect("/ws") as ws:
        assert ask(ws, "hi", photo)[1] == {"type": "error", "text": main.BAD_PHOTO_MESSAGE}
        assert openai.requests == []
        ask(ws, "no photo now")
    assert contents(openai.requests[-1]) == ["no photo now"]


def test_photos_are_rate_limited(client, openai, monkeypatch):
    monkeypatch.setattr(main, "photo_limiter", RateLimiter(1, 1000, 1000))
    with client.websocket_connect("/ws") as ws:
        ask(ws, "one", JPEG)
        assert ask(ws, "two", JPEG)[1] == {"type": "error", "text": main.PHOTO_BUSY_MESSAGE}
        assert ask(ws, "text still works")[1] == {"type": "done"}


def test_image_is_shown(client):
    page = client.post("/image", data={"user_input": "a rose"})
    assert page.status_code == 200
    assert "data:image/jpeg;base64,QUJD" in page.text


def test_image_error_is_friendly(client, openai):
    openai.error = RuntimeError("secret detail")
    page = client.post("/image", data={"user_input": "a rose"})
    assert page.status_code == 502
    assert main.FAILED_MESSAGE in page.text
    assert "secret detail" not in page.text


def test_image_is_rate_limited(client, openai, monkeypatch):
    monkeypatch.setattr(main, "image_limiter", RateLimiter(1, 1000, 1000))
    client.post("/image", data={"user_input": "a rose"})
    assert client.post("/image", data={"user_input": "a rose"}).status_code == 429
    assert len(openai.requests) == 1


def test_empty_image_prompt_is_rejected(client, openai):
    assert client.post("/image", data={"user_input": "  "}).status_code == 400
    assert openai.requests == []


def test_image_prompt_cannot_add_code_to_the_page(client):
    page = client.post("/image", data={"user_input": "<script>alert(1)</script>"})
    assert "<script>alert(1)" not in page.text
    assert "&lt;script&gt;alert(1)" in page.text


def test_image_line_breaks_count_once(client, openai):
    prompt = "a\r\n" * (main.MAX_INPUT_CHARS // 2 - 1) + "aa"
    assert client.post("/image", data={"user_input": prompt}).status_code == 200
    assert len(openai.requests[-1]["prompt"]) == main.MAX_INPUT_CHARS


def test_too_long_image_prompt_is_kept(client, openai):
    prompt = "x" * (main.MAX_INPUT_CHARS + 1)
    page = client.post("/image", data={"user_input": prompt})
    assert page.status_code == 400
    assert prompt in page.text
    assert openai.requests == []


def test_limiter_windows_reset():
    now = [0.0]
    limiter = RateLimiter(per_minute=1, per_visitor_day=2, per_day=3, clock=lambda: now[0])
    assert limiter.allow("a") and not limiter.allow("a")
    assert limiter.allow("b")
    now[0] = 60
    assert limiter.allow("a")
    assert not limiter.allow("c")  # Daily cap covers everyone
    now[0] = 86400
    assert limiter.allow("c")


def test_one_visitor_cannot_use_up_the_day():
    now = [0.0]
    limiter = RateLimiter(per_minute=1, per_visitor_day=2, per_day=100, clock=lambda: now[0])
    for minute in range(2):
        now[0] = minute * 60
        assert limiter.allow("greedy")
    now[0] = 120
    assert not limiter.allow("greedy")
    assert limiter.allow("someone else")
    now[0] = 86400
    assert limiter.allow("greedy")


@pytest.mark.parametrize(
    "headers, visitor",
    [
        ({"cf-connecting-ip": "1.2.3.4", "x-forwarded-for": "9.9.9.9"}, "1.2.3.4"),
        ({"x-forwarded-for": "1.2.3.4, 5.6.7.8"}, "1.2.3.4"),
        ({"cf-connecting-ip": "2001:db8:1:2:3:4:5:6"}, "2001:db8:1:2::/64"),
        ({"x-forwarded-for": "nonsense"}, "nonsense"),
        ({}, "10.0.0.1"),
    ],
)
def test_visitor_is_identified(headers, visitor):
    connection = SimpleNamespace(headers=headers, client=SimpleNamespace(host="10.0.0.1"))
    assert main.visitor_id(connection) == visitor


def test_other_websites_cannot_use_the_app(client, openai):
    other = {"origin": "https://other.example"}
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers=other):
            pass
    page = client.post("/image", data={"user_input": "a rose"}, headers=other)
    assert page.status_code == 403
    assert openai.requests == []


def test_own_pages_can_use_the_app(client):
    own = {"origin": "http://testserver"}
    with client.websocket_connect("/ws", headers=own) as ws:
        assert ask(ws, "hi")[1] == {"type": "done"}
    assert client.post("/image", data={"user_input": "a rose"}, headers=own).status_code == 200


@pytest.mark.parametrize("path", ["/", "/image"])
def test_page_assets_exist(client, path):
    assets = set(re.findall(r'(?:src|href)="(/static/[^"]+)"', client.get(path).text))
    assert assets
    for asset in assets:
        assert client.get(asset).status_code == 200, asset
