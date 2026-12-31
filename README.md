# Daffodil

[![Tests](https://github.com/laura-mahoney/daffodil-chatbot/actions/workflows/tests.yml/badge.svg)](https://github.com/laura-mahoney/daffodil-chatbot/actions/workflows/tests.yml)

An AI gardening assistant for houseplants, herbs and flowers. Ask a question and get clear care steps as they're written, share a photo to find out what's wrong with a plant, or describe a garden and get a picture of it.

**[Try the live demo](https://daffodil-chatbot.onrender.com/)** (the first visit can take a minute or so while the server wakes up)

![Daffodil's welcome screen, with a card for plant photos, starter questions and tips](docs/welcome.jpg)

![Daffodil answering a question about windowsill herbs](docs/chat.jpg)

## Features

- Replies stream in as they're generated, with headings, lists and bold text
- Remembers the conversation, and keeps each visitor's chat private from other visitors
- Diagnoses plant problems from a photo you drag in, paste or choose
- Creates garden images that you can download
- Offers starter questions and tips for getting better answers
- Works on phones and desktops

## Built with

- **Backend:** Python, FastAPI, WebSockets and the OpenAI API
- **Frontend:** Jinja2 templates with plain HTML, CSS and JavaScript
- **Testing:** pytest and GitHub Actions
- **Hosting:** Render

## How it works

1. The chat page opens a WebSocket to the FastAPI server.
2. The server adds the question to that visitor's conversation and sends it to OpenAI.
3. Each piece of the reply is passed to the browser as it arrives, and the page formats it as it grows.

A few design decisions:

- **One conversation per connection.** Chat history lives only as long as the WebSocket, so visitors can't see each other's messages and no database is needed. The trade-off is that refreshing the page starts a new chat.
- **Limits on use.** The demo is public and each request costs money, so each visitor has a limit per minute and per day, and everyone together has a daily limit. Other websites can't use the chat. There are also caps on message length and conversation history.
- **Safe formatting.** AI replies are untrusted text. A small Markdown renderer builds page elements directly and never inserts reply text as HTML.
- **Small, private photos.** The browser shrinks each photo before sending it, which keeps costs down and strips hidden details such as location. The app never saves photos to disk, and only the latest one stays in the conversation.
- **No frontend framework.** The app has two pages, so plain JavaScript keeps it small, with no build step.

## Run it locally

You'll need Python 3.12 and an [OpenAI API key](https://platform.openai.com/api-keys) with credit.

```bash
git clone https://github.com/laura-mahoney/daffodil-chatbot.git
cd daffodil-chatbot
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

Add your key to `.env`, then start the app:

```bash
uvicorn main:app --reload
```

Open <http://localhost:8000>.

You can also change the models and usage limits in `.env`. See [.env.example](.env.example) for the options.

## Run the tests

```bash
pytest
```

The tests use a stand-in for OpenAI, so they don't need a key or cost anything.
