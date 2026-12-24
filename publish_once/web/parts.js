// Pieces that the desk and the demo share. Texts are always set as text, never as markup.
export function element(tag, className = "", ...content) {
  const made = document.createElement(tag);
  if (className) made.className = className;
  made.append(...content.filter((part) => part !== null && part !== undefined));
  return made;
}

export function link(text, href) {
  const made = element("a", "", text);
  made.href = href;
  made.rel = "noopener";
  return made;
}

export function button(text, action, className = "") {
  const made = element("button", className, text);
  made.type = "button";
  made.addEventListener("click", action);
  return made;
}

export function strip(files, folder) {
  const made = element("div", "strip");
  for (const { name, alt } of files) {
    if (name.endsWith(".pdf")) {
      made.append(element("div", "file", link("Open the PDF", folder + name)));
      continue;
    }
    const picture = element("img");
    Object.assign(picture, { src: folder + name, alt, width: 1080, height: 1350 });
    made.append(picture);
  }
  return made;
}

export function log(events, format) {
  return element("ol", "log", ...events.map(({ at, note }) => {
    const time = element("time", "", format(at));
    time.dateTime = at;
    return element("li", "", time, element("span", "", note));
  }));
}

// A sentence in which the figures are marked.
export function marked(sentence, marks) {
  let end = 0;
  const parts = marks.flatMap(([start, stop]) => {
    const before = sentence.slice(end, start);
    end = stop;
    return [before, element("mark", "", sentence.slice(start, stop))];
  });
  return [...parts, sentence.slice(end)];
}

export const STATES = {
  approved: "planned", sending: "sending", accepted: "taken", live: "live",
  unsure: "unclear", asking: "unclear", failed: "failed", missed: "missed", rejected: "rejected",
};

export const mark = (state) => element("span", `mark ${state}`, STATES[state] ?? state);
