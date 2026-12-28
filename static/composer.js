// The input shared by the chat and image pages: it grows with its text,
// Enter submits, and Shift+Enter adds a line.
const composer = (() => {
    const form = document.getElementById("composer");
    const input = document.getElementById("userInput");
    const sendButton = form.querySelector(".send");
    let busy = false;

    function refresh() {
        input.style.height = "auto";
        input.style.height = `${input.scrollHeight}px`;
        sendButton.disabled = busy || !input.value.trim();
    }

    input.addEventListener("input", refresh);
    window.addEventListener("resize", refresh);
    input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
        event.preventDefault();
        if (!sendButton.disabled) form.requestSubmit();
    });

    for (const starter of document.querySelectorAll("[data-starter]")) {
        starter.addEventListener("click", () => {
            if (busy) return;
            input.value = starter.textContent.trim();
            refresh();
            form.requestSubmit();
        });
    }

    // On touch screens, focusing would cover the page with the keyboard.
    function focus() {
        if (window.matchMedia("(hover: hover)").matches) input.focus();
    }

    refresh();
    document.fonts?.ready.then(refresh);

    return {
        form,
        input,
        focus,
        clear() {
            input.value = "";
            refresh();
        },
        setBusy(value) {
            busy = value;
            refresh();
        },
    };
})();
