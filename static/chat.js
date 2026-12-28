const scheme = window.location.protocol === "https:" ? "wss" : "ws";
const socketUrl = `${scheme}://${window.location.host}/ws`;
const scroller = document.getElementById("scroller");
const welcome = document.getElementById("welcome");
const messages = document.getElementById("messages");
const newChatButton = document.getElementById("newChat");
const bloom = document.getElementById("bloomTemplate");

let ws = null;
let reply = null; // The reply being streamed: { element, text, source }
let hasContext = false; // Whether the server remembers earlier messages

function addMessage(kind, text = "") {
    const element = document.createElement("div");
    element.className = `message ${kind}`;
    if (kind.startsWith("bot")) {
        const avatar = document.createElement("span");
        avatar.className = "tile";
        avatar.append(bloom.content.cloneNode(true));
        element.append(avatar);
    }
    const body = document.createElement("div");
    body.className = "text";
    body.textContent = text;
    element.append(body);
    messages.append(element);
    scrollToLatest();
    return { element, text: body, source: "" };
}

function scrollToLatest() {
    scroller.scrollTop = scroller.scrollHeight;
}

function isNearBottom() {
    return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
}

function startWaiting() {
    composer.setBusy(true);
    messages.setAttribute("aria-busy", "true");
    reply = addMessage("bot thinking", "Thinking…");
}

function stopWaiting() {
    if (reply && !reply.source) reply.element.remove();
    reply = null;
    messages.setAttribute("aria-busy", "false");
    composer.setBusy(false);
}

function connect() {
    const socket = new WebSocket(socketUrl);
    socket.onmessage = (event) => {
        if (socket !== ws || !reply) return;
        const data = JSON.parse(event.data);
        if (data.type === "delta") {
            // Follow the reply unless the reader has scrolled up.
            const follow = isNearBottom();
            reply.source += data.text;
            reply.element.classList.remove("thinking");
            reply.text.replaceChildren(renderMarkdown(reply.source));
            if (follow) scrollToLatest();
            return;
        }
        stopWaiting();
        if (data.type === "error") addMessage("note", data.text);
        else {
            hasContext = true;
            if (data.note) addMessage("note", data.note);
        }
    };
    socket.onclose = () => {
        if (socket !== ws) return;
        ws = null;
        if (reply) {
            stopWaiting();
            addMessage("note", "The connection was lost. Please send your message again.");
        }
    };
    return socket;
}

composer.form.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = composer.input.value.trim();
    if (!text || reply) return;

    if (!ws) {
        ws = connect();
        if (hasContext) {
            addMessage("note", "Reconnected. Daffodil no longer remembers the messages above.");
            hasContext = false;
        }
    }
    welcome.hidden = true;
    newChatButton.hidden = false;
    addMessage("user", text);
    composer.clear();
    startWaiting();

    if (ws.readyState === WebSocket.OPEN) {
        ws.send(text);
    } else {
        ws.addEventListener("open", (e) => e.target.send(text), { once: true });
    }
});

newChatButton.addEventListener("click", () => {
    const old = ws;
    ws = connect(); // The server keeps one conversation per connection
    old?.close();
    hasContext = false;
    stopWaiting();
    messages.replaceChildren();
    welcome.hidden = false;
    newChatButton.hidden = true;
    scroller.scrollTop = 0;
    composer.focus();
});

ws = connect();
composer.focus();
