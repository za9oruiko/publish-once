import { element, strip } from "./parts.js";

const at = (selector) => document.querySelector(selector);
const format = new Intl.DateTimeFormat("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" });
let last = "";

function card({ text, at: time, files }) {
  const when = element("time", "", format.format(new Date(time)));
  return element("article", "card", element("div", "said", element("strong", "", "Robin"), when),
    element("p", "", text), files.length ? strip(files, "/") : null);
}

function option([name, text]) {
  const made = element("option", "", text);
  made.value = name;
  return made;
}

async function refresh() {
  const text = await (await fetch("/feed")).text();
  if (text === last) return;
  last = text;
  const { troubles, next, posts } = JSON.parse(text);
  at("#trouble").replaceChildren(...Object.entries({ "": "all goes well", ...troubles }).map(option));
  at("#trouble").value = next;
  at("#posts").replaceChildren(...(posts.length ? posts.map(card)
    : [element("p", "soft", "Nothing here yet. Approve a post at the desk.")]));
}

at("#trouble").addEventListener("change", (event) =>
  fetch("/trouble", { method: "POST", body: JSON.stringify({ trouble: event.target.value }) }));
await refresh();
setInterval(() => refresh().catch(() => {}), 1000);
