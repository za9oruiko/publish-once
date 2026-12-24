import { button, element, link, log, mark, marked, strip } from "./parts.js";

const at = (selector) => document.querySelector(selector);
const CONTROLS = "a, button, input, summary, textarea";
const NAMES = { mastodon: "Mastodon", linkedin: "LinkedIn" };
const drawn = {};
let zone = "UTC";

function format(time, seconds = false) {
  const options = { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: zone };
  return new Intl.DateTimeFormat("en-GB", seconds ? { ...options, second: "2-digit" } : options).format(new Date(time));
}
const exact = (time) => format(time, true);

async function decide(post, what, more = {}, method = "POST") {
  at("#told").textContent = "";
  let done = false;
  try {
    const reply = await fetch(`/posts/${post.id}${what && `/${what}`}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seen: post.hash, ...more }),
    });
    done = reply.ok;
    const { detail } = await reply.json();
    if (!done) at("#told").textContent = typeof detail === "string" ? detail : "This did not work.";
  } catch {
    at("#told").textContent = "The program does not answer. Look again before you repeat it.";
  }
  await refresh();
  return done;
}

const firstLine = (post) => post.text.split("\n")[0];

function proof({ proofs, unknown }) {
  const made = element("div", "proof", element("h3", "", "What the source says"));
  for (const fault of unknown) made.append(element("p", "missing", `${fault}.`));
  for (const { sentence, marks } of proofs) made.append(element("p", "", ...marked(sentence, marks)));
  if (!proofs.length && !unknown.length) made.append(element("p", "soft", "The text contains no figures."));
  return made;
}

function editor(post, holder) {
  const area = element("textarea");
  area.rows = 10;
  area.value = post.text;
  area.setAttribute("aria-label", "Text of the post");
  const close = () => {
    area.remove();
    delete drawn.drafts;
    return refresh();
  };
  holder.replaceChildren(area, element("div", "buttons",
    button("Save", async () => await decide(post, "", { text: area.value }, "PUT") && close(), "main"),
    button("Cancel", close)));
  holder.closest("article").classList.add("writing");  // nobody approves the old text by mistake
  area.focus();
}

function draft(post, slot) {
  const { source, url, model, tries, openings = [] } = post.evidence;
  const text = element("div", "", element("div", "post", post.text));
  const others = openings.map((opening) => button(opening, () =>
    decide(post, "", { text: post.text.replace(firstLine(post), opening) }, "PUT")));
  const made = element("p", "soft", `Written by ${model}${tries > 1 ? ", after one correction" : ""}. Source: `,
    link(source, url), ".");
  return named(`draft-${post.id}`, element("article", "card draft", strip(post.files, "/files/"),
    element("div", "columns", text, proof(post)),
    source ? made : null,
    others.length ? named(`openings-${post.id}`, element("details", "", element("summary", "", "Other openings"),
      element("div", "buttons", ...others))) : null,
    element("div", "buttons",
      button(`Approve for ${format(slot)}`, () => decide(post, "approve"), "main"),
      button("Edit", () => editor(post, text)),
      button("Reject", () => decide(post, "reject")))));
}

function question(post) {
  const place = element("input");
  Object.assign(place, { type: "url", placeholder: "Address of the post, if you like" });
  place.setAttribute("aria-label", "Address of the post");
  return named(`question-${post.id}`, element("article", "card alert",
    element("h3", "", `Please look at the post for ${format(post.slot)}`),
    element("p", "post", firstLine(post)), element("p", "soft", post.note),
    post.url ? element("p", "", link("Open the post", post.url)) : null,
    log(post.events, exact),
    element("div", "buttons", place,
      button("It is up", () => decide(post, "found", place.value ? { url: place.value } : {}), "main"),
      button("It is not there, plan it again", () => decide(post, "again")))));
}

function planned(slot, post, late) {
  if (!post) return element("li", "", element("div", "empty", "empty"), format(slot));
  const picture = post.files.find(({ name }) => !name.endsWith(".pdf"));
  return named(`planned-${post.id}`, element("li", "",
    picture ? strip([picture], "/files/").firstChild : element("div", "empty", "PDF"),
    format(slot), late ? element("span", "late", `Late. ${post.note}`) : null,
    element("span", "soft", firstLine(post)), button("Take back", () => decide(post, "back"))));
}

function past(post) {
  const details = named(`past-${post.id}`, element("details", "past", element("summary", "",
    element("span", "", format(post.slot)), mark(post.state), element("span", "", firstLine(post)))));
  if (post.url) details.append(element("p", "", link("Open the post", post.url)));
  details.append(log(post.events, exact));
  if (["failed", "missed"].includes(post.state)) {
    details.append(element("div", "buttons", button("Plan it again", () => decide(post, "again")),
      button("Reject", () => decide(post, "reject"))));
  }
  return details;
}

function named(name, card) {
  card.id = name;
  return card;
}

// Draws a part of the page again if something in it has changed. What a person has opened stays open, the focus
// stays where it was, and a card in which they are writing stays as it is, even if the draft is gone.
function draw(name, data, cards, otherwise) {
  const now = JSON.stringify([data, zone]), parent = at(`#${name}`);
  if (drawn[name] === now) return;
  drawn[name] = now;
  const active = parent.contains(document.activeElement) ? document.activeElement : null;
  const place = active?.closest("[id]"), order = place && [...place.querySelectorAll(CONTROLS)].indexOf(active);
  const open = [...parent.querySelectorAll("details[open]")].map(({ id }) => id);
  const kept = [...parent.querySelectorAll(":scope > :has(textarea, input:focus, input:not(:placeholder-shown))")];
  const gone = kept.filter(({ id }) => at(`#${id} textarea`) && !cards.some((card) => card.id === id));
  const made = [...gone, ...cards.map((card) => kept.find(({ id }) => id === card.id) ?? card)];
  parent.replaceChildren(...(made.length ? made : otherwise ? [element("p", "soft", otherwise)] : []));
  for (const id of open) document.getElementById(id)?.setAttribute("open", "");
  if (!active) return;
  if (parent.contains(active)) active.focus();
  else (document.getElementById(place.id)?.querySelectorAll(CONTROLS)[order] ?? parent).focus();
}

function show({ network, ideas, problems, asking, drafts, late, plan, free, ...state }) {
  zone = state.zone;
  const next = plan.find(({ post }) => post);
  at("#summary").textContent = [next ? `Next post ${format(next.slot)}` : "Nothing is planned",
    `${ideas} ${ideas === 1 ? "idea" : "ideas"} in stock`, NAMES[network]].join(" · ");
  at("#alerts").hidden = !problems.length && !asking.length;
  draw("questions", asking, asking.map(question));
  draw("problems", problems, problems.map((text) => element("li", "", text)));
  draw("drafts", [drafts, free], drafts.map((post) => draft(post, free)), "Nothing is waiting for you.");
  draw("plan", [late, plan], [...late.map((post) => planned(post.slot, post, true)),
    ...plan.map(({ slot, post }) => planned(slot, post))].slice(0, plan.length));
  draw("past", state.past, state.past.map(past), "Nothing has been published yet.");
}

async function refresh() {
  try {
    show(await (await fetch("/posts")).json());
  } catch {
    at("#summary").textContent = "The program does not answer.";
  }
}

await refresh();
setInterval(refresh, 5000);
