// The plant photo waiting to be sent: dropped, pasted or chosen from a file.
// Photos are redrawn smaller before sending, which also removes hidden details
// such as where they were taken.
const plantPhoto = (() => {
    const MAX_SIDE = 1024;
    const chooser = document.getElementById("photoChooser");
    const preview = document.getElementById("photoPreview");
    const thumbnail = preview.querySelector("img");
    const errorText = document.getElementById("photoError");
    const dropHint = document.getElementById("dropHint");

    let current = null; // { blob, url, width, height }
    let latestRequest = 0;
    let dropTimer = null;

    function set(photo) {
        latestRequest++;
        current = photo;
        errorText.hidden = true;
        preview.hidden = !photo;
        if (photo) thumbnail.src = photo.url;
        else thumbnail.removeAttribute("src");
        composer.setPhotoState(photo ? "ready" : "none");
    }

    async function shrink(file) {
        const bitmap = await createImageBitmap(file);
        const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(bitmap.width * scale));
        canvas.height = Math.max(1, Math.round(bitmap.height * scale));
        const context = canvas.getContext("2d");
        context.fillStyle = "#fff"; // JPEG has no transparency
        context.fillRect(0, 0, canvas.width, canvas.height);
        context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        bitmap.close();
        const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
        if (!blob) throw new Error("The photo could not be converted");
        return { blob, url: URL.createObjectURL(blob), width: canvas.width, height: canvas.height };
    }

    async function add(file) {
        const request = ++latestRequest;
        composer.setPhotoState("preparing");
        try {
            const photo = await shrink(file);
            if (request !== latestRequest) return; // A newer photo replaced this one
            set(photo);
            composer.focus();
        } catch {
            if (request !== latestRequest) return;
            composer.setPhotoState(current ? "ready" : "none");
            errorText.textContent = "That file couldn’t be opened as a photo. Please try a JPG or PNG.";
            errorText.hidden = false;
        }
    }

    for (const button of document.querySelectorAll("[data-choose-photo]")) {
        button.addEventListener("click", () => chooser.click());
    }
    chooser.addEventListener("change", () => {
        if (chooser.files[0]) add(chooser.files[0]);
        chooser.value = ""; // So the same photo can be chosen again
    });
    preview.querySelector("button").addEventListener("click", () => {
        set(null);
        composer.focus();
    });

    // Browsers repeat "dragover" while a file is over the page, so the hint
    // hides once the events stop.
    window.addEventListener("dragover", (event) => {
        if (!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
        dropHint.hidden = false;
        clearTimeout(dropTimer);
        dropTimer = setTimeout(() => (dropHint.hidden = true), 500);
    });
    window.addEventListener("drop", (event) => {
        if (!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        clearTimeout(dropTimer);
        dropHint.hidden = true;
        if (event.dataTransfer.files[0]) add(event.dataTransfer.files[0]);
    });
    composer.input.addEventListener("paste", (event) => {
        const file = [...event.clipboardData.files].find((f) => f.type.startsWith("image/"));
        // Text copied from documents can include a picture of itself.
        if (!file || event.clipboardData.types.includes("text/plain")) return;
        event.preventDefault();
        add(file);
    });

    return {
        get current() {
            return current;
        },
        set,
    };
})();
