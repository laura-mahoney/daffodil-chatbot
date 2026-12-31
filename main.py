import base64
import ipaddress
import logging
import os
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI, Form, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from openai import AsyncOpenAI

from rate_limit import RateLimiter

load_dotenv()

logger = logging.getLogger("daffodil")

CHAT_MODEL = os.getenv("CHAT_MODEL", "gpt-6-luna")
IMAGE_MODEL = os.getenv("IMAGE_MODEL", "gpt-image-2.6-flare")

MAX_INPUT_CHARS = 2000
MAX_REPLY_TOKENS = 1500
MAX_HISTORY_MESSAGES = 20
MAX_PHOTO_BYTES = 2_000_000  # The page sends photos far smaller than this

SYSTEM_PROMPT = (
    "You are a plant and flower specialist AI, completely dedicated to teaching others how "
    "to garden and take care of house plants. Please provide clear instructions on how to "
    "take care of plants, herbs, and flowers. Help people understand how to take care of "
    "their plants, herbs, and flowers. Format answers with short paragraphs, bold key terms, "
    "and bulleted or numbered lists. Don't use tables. "
    "Keep every answer under 400 words, even when asked for a long or complete guide. If a "
    "topic needs more, cover the essentials and offer to go deeper on one part. "
    "When someone shares a photo, say which plant it looks like, what you can see, the most "
    "likely cause and how sure you are, then what to do next. If the photo is too unclear to "
    "tell, ask for a closer or brighter one. If it doesn't show a plant, say so and ask for "
    "one that does. Never say from a photo that a plant is safe to eat."
)

BUSY_MESSAGE = "Daffodil is getting a lot of requests right now. Please try again later."
FAILED_MESSAGE = "Sorry, something went wrong. Please try again."
CUT_OFF_MESSAGE = "That answer reached the length limit. Ask Daffodil to continue for the rest."
PHOTO_QUESTION = "What's wrong with this plant, and how can I help it?"
PHOTO_BUSY_MESSAGE = (
    "Daffodil can't look at more photos right now. Please try again later, or describe the plant."
)
BAD_PHOTO_MESSAGE = "That photo couldn't be read. Please try a different one."
TOO_LONG_MESSAGE = f"Please keep messages under {MAX_INPUT_CHARS} characters."

app = FastAPI()

BASE_DIR = Path(__file__).parent
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")

chat_limiter = RateLimiter(
    per_minute=int(os.getenv("CHAT_LIMIT_PER_MINUTE", "10")),
    per_visitor_day=int(os.getenv("CHAT_LIMIT_PER_VISITOR_DAY", "50")),
    per_day=int(os.getenv("CHAT_LIMIT_PER_DAY", "500")),
)
photo_limiter = RateLimiter(
    per_minute=int(os.getenv("PHOTO_LIMIT_PER_MINUTE", "5")),
    per_visitor_day=int(os.getenv("PHOTO_LIMIT_PER_VISITOR_DAY", "15")),
    per_day=int(os.getenv("PHOTO_LIMIT_PER_DAY", "100")),
)
image_limiter = RateLimiter(
    per_minute=int(os.getenv("IMAGE_LIMIT_PER_MINUTE", "2")),
    per_visitor_day=int(os.getenv("IMAGE_LIMIT_PER_VISITOR_DAY", "5")),
    per_day=int(os.getenv("IMAGE_LIMIT_PER_DAY", "25")),
)

_client: AsyncOpenAI | None = None


def get_client() -> AsyncOpenAI:
    """Create the OpenAI client on first use, so the pages load without a key."""
    global _client
    if _client is None:
        # OPENAI_API_SECRET_KEY is the name existing deployments use for chat.
        key = os.getenv("OPENAI_API_SECRET_KEY") or os.getenv("OPENAI_API_KEY")
        _client = AsyncOpenAI(api_key=key, timeout=60)
    return _client


def visitor_id(connection: Request | WebSocket) -> str:
    # Cloudflare, in front of the live site, sets cf-connecting-ip itself. Without it,
    # use the first forwarded address. That can be faked, so the limiters also have a
    # daily cap that counts everyone together.
    address = (
        connection.headers.get("cf-connecting-ip")
        or connection.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (connection.client.host if connection.client else "unknown")
    )
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    # One home or phone usually has a whole /64 block of IPv6 addresses to pick from.
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else address


def from_another_site(connection: Request | WebSocket) -> bool:
    """Tell if a browser sent this from another website, which would use up our limits."""
    origin = connection.headers.get("origin")
    return origin is not None and urlsplit(origin).netloc != connection.headers.get("host")


def photo_message(question: str, photo: bytes) -> dict:
    url = f"data:image/jpeg;base64,{base64.b64encode(photo).decode()}"
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": url}},
        ],
    }


def without_photo(message: dict) -> dict:
    """Keep only the text of a message, so old photos aren't paid for again."""
    if isinstance(message["content"], str):
        return message
    return {**message, "content": message["content"][0]["text"] + " (earlier photo removed)"}


@app.get("/", response_class=HTMLResponse)
async def chat_page(request: Request):
    return templates.TemplateResponse(
        request, "home.html", {"max_input_chars": MAX_INPUT_CHARS}
    )


@app.websocket("/ws")
async def chat(websocket: WebSocket):
    """Stream replies as JSON events: delta (text), done (optional note), or error (text).

    A photo arrives as a binary message just before the question about it.
    The conversation belongs to this connection, so visitors never share one.
    """
    if from_another_site(websocket):
        await websocket.close()
        return
    await websocket.accept()
    history: list[dict] = []
    waiting_photo: bytes | None = None

    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if message.get("bytes") is not None:
                waiting_photo = message["bytes"]
                continue

            photo, waiting_photo = waiting_photo, None
            user_input = (message.get("text") or "").strip()
            if photo is not None and not user_input:
                user_input = PHOTO_QUESTION
            if not user_input:
                await websocket.send_json({"type": "done"})
                continue
            if len(user_input) > MAX_INPUT_CHARS:
                await websocket.send_json({"type": "error", "text": TOO_LONG_MESSAGE})
                continue
            if photo is not None and not (
                photo.startswith(b"\xff\xd8\xff") and len(photo) <= MAX_PHOTO_BYTES
            ):
                await websocket.send_json({"type": "error", "text": BAD_PHOTO_MESSAGE})
                continue
            if not chat_limiter.allow(visitor_id(websocket)):
                await websocket.send_json({"type": "error", "text": BUSY_MESSAGE})
                continue
            if photo is not None and not photo_limiter.allow(visitor_id(websocket)):
                await websocket.send_json({"type": "error", "text": PHOTO_BUSY_MESSAGE})
                continue

            if photo is None:
                pending = [*history, {"role": "user", "content": user_input}]
            else:
                pending = [*map(without_photo, history), photo_message(user_input, photo)]
            reply = ""
            cut_off = False
            try:
                stream = await get_client().chat.completions.create(
                    model=CHAT_MODEL,
                    messages=[{"role": "system", "content": SYSTEM_PROMPT}, *pending],
                    # This model only accepts a temperature with reasoning off.
                    reasoning_effort="none",
                    temperature=0.6,
                    max_completion_tokens=MAX_REPLY_TOKENS,
                    stream=True,
                )
                async with stream:
                    async for chunk in stream:
                        if not chunk.choices:
                            continue
                        choice = chunk.choices[0]
                        cut_off = cut_off or choice.finish_reason == "length"
                        if text := choice.delta.content:
                            reply += text
                            await websocket.send_json({"type": "delta", "text": text})
                if not reply:
                    raise RuntimeError("The model returned an empty reply")
            except WebSocketDisconnect:
                raise
            except Exception:
                logger.exception("Chat reply failed")
                await websocket.send_json({"type": "error", "text": FAILED_MESSAGE})
                continue

            pending.append({"role": "assistant", "content": reply})
            history = pending[-MAX_HISTORY_MESSAGES:]
            done = {"type": "done"}
            if cut_off:
                done["note"] = CUT_OFF_MESSAGE
            await websocket.send_json(done)
    except WebSocketDisconnect:
        pass


@app.get("/image", response_class=HTMLResponse)
async def image_page(request: Request):
    return render_image_page(request)


@app.post("/image", response_class=HTMLResponse)
async def create_image(request: Request, user_input: Annotated[str, Form()] = ""):
    if from_another_site(request):
        return render_image_page(request, 403, error=FAILED_MESSAGE)
    # Browsers send line breaks as two characters but count them as one.
    prompt = user_input.replace("\r\n", "\n").strip()
    if not prompt:
        return render_image_page(request, 400, error="Please describe an image first.")
    if len(prompt) > MAX_INPUT_CHARS:
        return render_image_page(request, 400, error=TOO_LONG_MESSAGE, prompt=prompt)
    if not image_limiter.allow(visitor_id(request)):
        return render_image_page(request, 429, error=BUSY_MESSAGE, prompt=prompt)

    try:
        response = await get_client().images.generate(
            model=IMAGE_MODEL,
            prompt=prompt,
            n=1,
            size="1024x1024",
            quality="low",
            output_format="jpeg",
        )
        image_url = f"data:image/jpeg;base64,{response.data[0].b64_json}"
    except Exception:
        logger.exception("Image generation failed")
        return render_image_page(request, 502, error=FAILED_MESSAGE, prompt=prompt)

    return render_image_page(request, image_url=image_url, prompt=prompt)


def render_image_page(request: Request, status_code: int = 200, **context):
    return templates.TemplateResponse(
        request,
        "image.html",
        {"max_input_chars": MAX_INPUT_CHARS, **context},
        status_code=status_code,
    )
