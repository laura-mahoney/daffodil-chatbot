// Turns the small part of Markdown the assistant uses into DOM nodes. Text is
// only ever added as text, so a reply can never inject HTML into the page.
function renderMarkdown(source) {
    const root = document.createDocumentFragment();
    const lists = []; // Open lists, outermost first: { element, indent }
    let paragraph = null;

    for (const line of source.split("\n")) {
        if (!line.trim()) {
            paragraph = null;
            continue;
        }

        const heading = line.match(/^\s{0,3}#{1,6}\s+(.*)$/);
        if (heading) {
            lists.length = 0;
            paragraph = null;
            root.append(withInline(document.createElement("h3"), heading[1]));
            continue;
        }

        const item = line.match(/^(\s*)(?:[-*+•]|(\d+)[.)])\s+(.*)$/);
        if (item) {
            paragraph = null;
            addListItem(root, lists, item[1].length, item[2], item[3]);
            continue;
        }

        // Indented text continues the current list item.
        if (lists.length && /^\s+/.test(line)) {
            const text = withInline(document.createElement("div"), line.trim());
            lists.at(-1).element.lastElementChild.append(text);
            continue;
        }

        lists.length = 0;
        if (paragraph) {
            paragraph.append(document.createElement("br"));
        } else {
            paragraph = document.createElement("p");
            root.append(paragraph);
        }
        withInline(paragraph, line.trim());
    }
    return root;
}

function addListItem(root, lists, indent, number, text) {
    const tag = number ? "OL" : "UL";
    while (lists.length && indent < lists.at(-1).indent) lists.pop();

    let list = lists.at(-1);
    if (list && indent === list.indent && list.element.tagName !== tag) {
        lists.pop();
        list = null;
    }
    if (!list || indent > list.indent) {
        const element = document.createElement(tag);
        if (number) element.start = Number(number);
        const parent = lists.at(-1)?.element.lastElementChild ?? root;
        parent.append(element);
        list = { element, indent };
        lists.push(list);
    }
    list.element.append(withInline(document.createElement("li"), text));
}

function withInline(parent, text) {
    const pattern = /\*\*(.+?)\*\*|\*(\S(?:.*?\S)?)\*|`([^`]+)`/g;
    let last = 0;
    for (const match of text.matchAll(pattern)) {
        parent.append(text.slice(last, match.index));
        const [whole, bold, italic, code] = match;
        const element = document.createElement(bold ? "strong" : italic ? "em" : "code");
        if (code) element.textContent = code;
        else withInline(element, bold ?? italic);
        parent.append(element);
        last = match.index + whole.length;
    }
    parent.append(text.slice(last));
    return parent;
}
