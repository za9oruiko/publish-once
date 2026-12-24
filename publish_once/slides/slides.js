// Fills the page with one carousel. Texts are set as text, so nothing a model writes can become markup.
const INKS = [
  { desk: "#d8cdb8", ink: "#1d3f8f", light: "#f7f2e7", accent: "#ffb347" },
  { desk: "#c9d3cf", ink: "#c8371f", light: "#fff4e4", accent: "#ffd98a" },
  { desk: "#dccfc2", ink: "#14543f", light: "#f3f0dc", accent: "#f2c14e" },
  { desk: "#cfd2dc", ink: "#5a2350", light: "#fbeee6", accent: "#ff9d76" },
  { desk: "#d3cbbd", ink: "#eab13a", light: "#2a1b0a", accent: "#a5281b" },
];

function element(tag, className, text) {
  const made = document.createElement(tag);
  if (className) made.className = className;
  if (text !== undefined) made.textContent = text;
  return made;
}

function postmark(source, date) {
  const holder = element("div");
  holder.innerHTML = `<svg class="postmark" viewBox="0 0 470 250">
    <defs><path id="ring" d="M125,125 m-88,0 a88,88 0 1,1 176,0 a88,88 0 1,1 -176,0"/></defs>
    <circle cx="125" cy="125" r="116" stroke-width="5"/><circle cx="125" cy="125" r="72" stroke-width="3"/>
    <text font-size="26"><textPath href="#ring" textLength="540"></textPath></text>
    <text class="day" x="125" y="122" text-anchor="middle" font-size="40"></text>
    <text class="year" x="125" y="158" text-anchor="middle" font-size="30"></text>
    ${[60, 95, 130, 165, 200].map((y) => `<path class="wave" stroke-width="5" d="M244,${y} q28,-16 56,0 t56,0 t56,0 t56,0"/>`).join("")}
  </svg>`;
  const [day, year] = date;
  const words = `SOURCE · ${source.toUpperCase()} · `;
  holder.querySelector("textPath").textContent = words.repeat(words.length > 24 ? 1 : 2);
  holder.querySelector(".day").textContent = day;
  holder.querySelector(".year").textContent = year;
  return holder.firstElementChild;
}

function slide(content, index, { source, date, slides }) {
  const kind = index === 0 ? "cover" : content.figure ? "number" : "plain";
  const made = element("section", `slide ${kind}`);
  const stamp = element("div", "stamp"), print = element("div", "print");
  const head = element("div", "head"), value = element("div", "value", index + 1), main = element("div", "main");
  value.append(element("small", "", `of ${slides.length}`));
  head.append(value, element("div", "", source));
  if (content.figure) main.append(element("div", "figure", content.figure));
  main.append(element("h1", "", content.title));
  if (content.text) main.append(element("p", "", content.text));
  print.append(head, main);
  if (index === 0) print.append(postmark(source, date));
  stamp.append(print);
  made.append(stamp);
  return made;
}

// Makes the largest line smaller until everything fits. What does not fit at the smallest size is reported.
function fit(made) {
  const main = made.querySelector(".main"), title = made.querySelector("h1"), figure = made.querySelector(".figure");
  const wide = (part) => part && part.scrollWidth > main.clientWidth;
  const tall = () => main.scrollHeight > main.clientHeight + 1;
  const shrink = (part, least, until) => {
    let size = parseFloat(getComputedStyle(part).fontSize);
    while (until() && size > least) part.style.fontSize = `${(size -= 4)}px`;
  };
  if (figure) shrink(figure, 120, () => wide(figure) || tall());
  shrink(title, 56, () => wide(title) || tall());
  return !wide(figure) && !wide(title) && !tall();
}

async function show(carousel) {
  const ink = INKS[carousel.ink % INKS.length];
  for (const [name, colour] of Object.entries(ink)) document.body.style.setProperty(`--${name}`, colour);
  document.body.replaceChildren(...carousel.slides.map((content, index) => slide(content, index, carousel)));
  await Promise.all([400, 800].map((weight) => document.fonts.load(`${weight} 40px Archivo`, "Aé")));
  await document.fonts.ready;
  return [...document.querySelectorAll(".slide")].map(fit);
}
