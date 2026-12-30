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
let sentPhoto = null; // Kept until its reply arrives, in case it must be sent again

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

function addUserMessage(text, photo) {
    const message = addMessage("user", text);
    if (!photo) return;
    const image = new Image(photo.width, photo.height);
    image.src = photo.url;
    image.alt = "Your photo";
    image.className = "sent-photo";
    message.element.prepend(image);
    message.text.hidden = !text;
    scrollToLatest();
}

function returnPhoto() {
    if (sentPhoto && !plantPhoto.current) plantPhoto.set(sentPhoto);
    sentPhoto = null;
    scrollToLatest();
}

function scrollToLatest() {
    scroller.scrollTop = scroller.scrollHeight;
}

function isNearBottom() {
    return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
}

// Keep the latest message in view when the text box grows, such as for a photo.
let atLatest = true;
scroller.addEventListener("scroll", () => (atLatest = isNearBottom()));
new ResizeObserver(() => {
    if (atLatest && messages.childElementCount) scrollToLatest();
}).observe(scroller);

function startWaiting() {
    composer.setBusy(true);
    messages.setAttribute("aria-busy", "true");
    reply = addMessage("bot thinking", sentPhoto ? "Looking at your photo…" : "Thinking…");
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
        if (data.type === "error") {
            addMessage("note", data.text);
            returnPhoto();
        } else {
            sentPhoto = null;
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
            returnPhoto();
        }
    };
    return socket;
}

function send(socket, text, photo) {
    if (photo) socket.send(photo.blob); // The server pairs it with the next text
    // On the live site, an empty message after a photo gets no reply, so send a space.
    socket.send(text || " ");
}

composer.form.addEventListener("submit", (event) => {
    event.preventDefault();
    const text = composer.input.value.trim();
    const photo = plantPhoto.current;
    if ((!text && !photo) || reply) return;

    if (!ws) {
        ws = connect();
        if (hasContext) {
            addMessage("note", "Reconnected. Daffodil no longer remembers the messages above.");
            hasContext = false;
        }
    }
    welcome.hidden = true;
    newChatButton.hidden = false;
    addUserMessage(text, photo);
    composer.clear();
    plantPhoto.set(null);
    sentPhoto = photo;
    startWaiting();

    if (ws.readyState === WebSocket.OPEN) {
        send(ws, text, photo);
    } else {
        ws.addEventListener("open", (e) => send(e.target, text, photo), { once: true });
    }
});

newChatButton.addEventListener("click", () => {
    const old = ws;
    ws = connect(); // The server keeps one conversation per connection
    old?.close();
    hasContext = false;
    stopWaiting();
    sentPhoto = null;
    plantPhoto.set(null);
    messages.replaceChildren();
    welcome.hidden = false;
    newChatButton.hidden = true;
    scroller.scrollTop = 0;
    composer.focus();
});

ws = connect();
composer.focus();
