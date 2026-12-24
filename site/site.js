import { button, element, mark, marked, strip } from "./parts.js";

const NETWORKS = {
  GoToSocial: "Speaks the language of Mastodon, but takes the same request twice, even with the same key.",
  Mastodon: "Recognises a repeated request by its key, for one hour.",
  LinkedIn: "Knows no keys, and lets only approved partners read posts. It seems to refuse a text it already has, and so does the pretended one here, but it promises nothing.",
};
const TROUBLES = {
  ANSWER_LOST: "Answer lost",
  LANDS_LATE: "Request late",
  REQUEST_LOST: "Request lost",
  ERROR_AFTER: "Error, but it is up",
  ERROR_BEFORE: "Error, and it is not",
  NONSENSE: "Unreadable answer",
  KILLED_AFTER: "Program dies after sending",
  KILLED_BEFORE: "Program dies before",
  NO_CONNECTION: "No connection",
  PAUSE: "Too many requests",
  "": "Nothing",
};
const at = (selector) => document.querySelector(selector);
const { stories, simulated, counts, posts } = await (await fetch("data.json")).json();

function chips(place, options, chosen) {
  for (const [value, text] of Object.entries(options)) {
    const input = element("input");
    Object.assign(input, { type: "radio", name: place, value, checked: value === chosen });
    at(`#${place}`).append(element("label", "", input, element("span", "", text)));
  }
  at(`#${place}`).addEventListener("change", tell);
}
const chosen = (place) => at(`#${place} input:checked`).value;

function stamp(number) {
  const holder = element("div");
  holder.innerHTML = `<svg class="stamp" viewBox="0 0 44 52" role="img">
    <rect width="44" height="52" fill="#f7f2e7"/><rect x="5" y="5" width="34" height="42" fill="${number > 1 ? "#1f2430" : "#c8371f"}"/>
    <text x="22" y="36" text-anchor="middle" font-size="28" font-weight="800" fill="#ffd98a"></text></svg>`;
  holder.querySelector("text").textContent = number;
  holder.firstElementChild.setAttribute("aria-label", number > 1 ? "The same post again" : "The post is up");
  return holder.firstElementChild;
}

function arrow(text, arrives, back = "") {
  const made = element("div", `arrow ${back} ${arrives ? "" : "lost"}`, text);
  if (!arrives) made.setAttribute("aria-label", `${text}. This gets lost.`);
  return made;
}

function row(step, number, before) {
  const between = element("div", "between");
  if (step.kind === "request") {
    between.append(arrow(step.text, step.arrived));
    if (step.arrived) between.append(arrow(step.answer ?? "Done", step.answer, "back"));
  } else if (step.kind === "late") {
    between.append(element("div", "arrow late", step.text));
  } else if (step.kind === "note") {
    between.append(element("div", "note", mark(step.state), step.text));
  } else {
    between.append(element("div", "event", step.text));
  }
  const made = element("li", step.kind, element("time", "", step.at), between, step.posts > before ? stamp(step.posts) : null);
  made.style.setProperty("--n", number);
  return made;
}

function verdict({ says, copies }) {
  if (says === "asking") return ["", `${copies ? "Followers see it once" : "It is not up"}. The program cannot know that, and asks a person.`];
  if (copies > 1) return ["bad", "Followers see it twice. The program says all went well."];
  if (says === "nothing") return ["bad", copies ? "It is up, and nobody has written that down." : "It is not up, and nobody has written that down."];
  return ["good", "Followers see it once, and the program knows."];
}

function count(name, number, bad) {
  return element("div", bad && number ? "bad" : "", element("dt", "", name), element("dd", "", number.toLocaleString("en")));
}

function show(way, story, numbers) {
  let before = 0;
  const rows = story.steps.map((step, number) => {
    const made = row(step, number, before);
    before = step.posts;
    return made;
  });
  const seen = Array.from({ length: story.copies }, () => {
    const cover = element("img");
    Object.assign(cover, { src: posts[0].files[0].name, alt: posts[0].files[0].alt });
    return cover;
  });
  const [mood, text] = verdict(story);
  const card = at(`#${way}`);
  card.replaceChildren(...[...card.children].slice(0, 2),
    element("div", "ends", element("span"), element("span", "", "Program"), element("span", "", "Network")),
    element("ol", "line", ...rows),
    element("div", "result", element("div", "seen", ...(seen.length ? seen : [element("div", "nothing", "no post")])),
      element("p", `verdict ${mood}`, text)),
    element("p", "soft small", `Out of ${simulated.toLocaleString("en")} posts, when every second request runs into trouble:`),
    element("dl", "counts", count("twice", numbers.twice, true), count("reported wrongly", numbers.wrong, true),
      count("not up", numbers.missing, true), way === "careful" ? count("asked a person", numbers.asked) : null));
}

function tell() {
  const network = chosen("networks"), pair = stories[network][chosen("troubles")];
  at("#about").textContent = NETWORKS[network];
  for (const way of ["usual", "careful"]) show(way, pair[way], counts[network][way]);
}

function open(post) {
  for (const [number, cover] of [...at(".album").children].entries()) {
    cover.setAttribute("aria-pressed", posts[number] === post);
  }
  const proofs = post.proofs.map(({ sentence, marks }) => element("p", "", ...marked(sentence, marks)));
  at(".open").replaceChildren(strip(post.files, ""), element("div", "columns", element("div", "post", post.text),
    element("div", "proof", element("h3", "", "What the source says"), ...proofs)));
}

function album() {
  at(".album").append(...posts.map((post) => {
    const cover = element("img");
    Object.assign(cover, { src: post.files[0].name, alt: post.files[0].alt, width: 1080, height: 1350 });
    const made = button("", () => open(post));
    made.append(cover);
    return made;
  }));
  open(posts[0]);
}

chips("troubles", TROUBLES, "ANSWER_LOST");
chips("networks", Object.fromEntries(Object.keys(NETWORKS).map((name) => [name, name])), "GoToSocial");
tell();
album();
