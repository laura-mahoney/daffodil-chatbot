const imageContent = document.getElementById("imageContent");
const painting = document.getElementById("painting");

function setPainting(value) {
    composer.setBusy(value);
    imageContent.hidden = value;
    painting.hidden = !value;
}

composer.form.addEventListener("submit", () => setPainting(true));

// Coming back with the browser's Back button can restore the loading state.
window.addEventListener("pageshow", () => setPainting(false));
