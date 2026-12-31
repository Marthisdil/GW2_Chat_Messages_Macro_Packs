// SPDX-License-Identifier: LGPL-3.0-only
// The page. Everything in a pack is a stranger's text: it only ever becomes text, never markup.
import {
  LANGUAGES, TYPES, downloadsOf, fold, languageOf, matches, ratedLabel, ratingOf, sort, typeOf, wordsOf,
} from "./search.js";

const REPOSITORY = "https://github.com/Marthisdil/GW2_Chat_Messages_Macro_Packs";
const FORMAT = 1;
const AT_ONCE = 100; // rows
const NEW_DAYS = 30;
const SECONDS = 30; // for loading a file
const ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const SECTIONS = [["root", "Library"], ["chains", "Chains"], ["scheduled", "Scheduled"]];
const CHANNELS = {
  current: "Current channel", emote: "Emote", say: "Say", map: "Map", party: "Party", squad: "Squad", team: "Team",
  reply: "Reply", whisper: "Whisper", guild: "Guild", guild1: "Guild 1", guild2: "Guild 2", guild3: "Guild 3",
  guild4: "Guild 4", guild5: "Guild 5", guild6: "Guild 6",
};
const MODES = { pve: "PvE", wvw: "WvW", pvp: "PvP" };

const at = (id) => document.getElementById(id);
const narrow = matchMedia("(max-width: 55rem)");
let ready = false; // the list is loaded
let packs = [];
let ratings = {};
let shown = AT_ONCE;
const contents = new Map(); // id: the promise of its file

// An element. A child that's a string becomes text.
function el(tag, properties = {}, ...children) {
  const made = Object.assign(document.createElement(tag), properties);
  made.append(...children.filter((child) => child !== null));
  return made;
}

const count = (number, one, many) => `${number.toLocaleString("en")} ${number === 1 ? one : many}`;
const starsOf = (rating) => `${rating.average.toFixed(1)} of 5`;
const day = (date) => date.slice(0, 10);

async function read(path) {
  // Not from the browser's copy without asking: a new list with old messages would be wrong.
  const answer = await fetch(path, { cache: "no-cache", signal: AbortSignal.timeout(SECONDS * 1000) });
  if (!answer.ok) throw new Error(`${path}: ${answer.status}`);
  return answer.json();
}

// --- The list ---

function marksOf(pack) {
  const isNew = Date.now() - Date.parse(pack.added) < NEW_DAYS * 24 * 60 * 60 * 1000;
  const marks = [[pack.official, "Official"], [isNew, "New"], [pack.machine_translated, "Machine-translated"],
    [pack.needs_advanced, "Uses Advanced options"]].filter(([has]) => has);
  return marks.length === 0 ? null : el("span", { className: "marks" }, ...marks.map(([, text]) =>
    el("span", { className: text === "Official" ? "mark official" : "mark" }, text)));
}

function row(pack, why, chosen) {
  const rating = ratingOf(pack, ratings);
  const stars = rating && el("span", { className: "rating" },
    `${starsOf(rating)} (${rating.votes.toLocaleString("en")})`);
  const link = el("a", { href: `#pack=${pack.id}` },
    el("span", { className: "name" }, pack.name), marksOf(pack),
    el("span", { className: "by" }, `by ${pack.author}`),
    el("span", { className: "numbers" }, stars, stars && " ", count(downloadsOf(pack, ratings), "download", "downloads")),
    why ? el("span", { className: "why" }, `Found in ${why}`) : null);
  if (pack.id === chosen) link.setAttribute("aria-current", "true");
  return el("li", {}, link);
}

function showList() {
  const filters = { type: at("type").value, language: at("language").value };
  const found = [];
  for (const pack of sort(packs, ratings, at("sort").value)) {
    const { hit, why } = matches(pack, at("query").value, filters);
    if (hit) found.push([pack, why]);
  }
  const chosen = chosenId();
  at("list").replaceChildren(...found.slice(0, shown).map(([pack, why]) => row(pack, why, chosen)));
  at("more").hidden = found.length <= shown;
  at("status").replaceChildren(packs.length === 0 ? "There are no packs here yet." :
    found.length === 0 ? "No pack has all of that. Try fewer words, or all types and languages." :
      `${found.length} of ${count(packs.length, "pack", "packs")}`);
}

// --- One pack ---

function chosenId() {
  const [, id] = /^#pack=(.*)$/.exec(location.hash) ?? [];
  return id !== undefined && ID.test(id) ? id : "";
}

function fact(name, ...value) {
  return value[0] ? [el("dt", {}, name), el("dd", {}, ...value)] : [];
}

function schedule(when) {
  if (when === null || typeof when !== "object") return "";
  const days = Array.isArray(when.days) ? when.days.join(", ") : when.days;
  const hours = when.from && when.to ? `${when.from} to ${when.to}` : "";
  const what = when.kind === "every" ? `every ${when.every_min} minutes` : when.kind === "at" ? `at ${when.at}` : "";
  return [what, when.times ? `${when.times} times` : "", hours, days].filter(Boolean).join(", ");
}

function settingsOf(node, maps) {
  const places = (node.map_ids ?? []).map((id) => maps.get(id) || `map ${id}`);
  return [
    places.length ? `Only in ${places.join(", ")}` : "",
    node.game_modes?.length ? `Only in ${node.game_modes.map((mode) => MODES[mode] ?? mode).join(", ")}` : "",
    node.random_line === true ? "Sends one of these lines at random" : "",
    node.cooldown_sec ? `Waits ${node.cooldown_sec} seconds before it can be sent again` : "",
    node.schedule ? `Reminds you ${schedule(node.schedule)}` : "",
  ].filter(Boolean).map((text) => el("p", { className: "setting" }, text));
}

const notesOf = (node) => [node.note, node.chain_note].filter(Boolean)
  .map((text) => el("p", { className: "note" }, `Note: ${text}`));

function chatLine(line) {
  const channel = Object.hasOwn(CHANNELS, line.channel) ? line.channel : "";
  let label = channel ? CHANNELS[channel] : line.channel;
  if (line.squad_broadcast) label = "Squad broadcast";
  if (line.whisper_to) label += ` to ${line.whisper_to}`;
  const kind = /^guild[1-6]$/.test(channel) ? "guild-slot" : channel || "current";
  return el("li", {}, el("bdi", { className: `channel ${kind}` }, `[${label}]`), " ", el("bdi", {}, line.message));
}

function macroOf(node, maps) {
  return el("div", { className: "macro" }, el("h4", {}, node.name), ...settingsOf(node, maps), ...notesOf(node),
    el("ul", { className: "chat" }, ...node.lines.map(chatLine)));
}

// A folder or a chain. Open: the folders at the top, the chains of a small pack, and what was searched for.
function branchOf(node, maps, words, depth, few) {
  const inside = node.children.map((child) => nodeOf(child, maps, words, depth + 1, few));
  const isFound = words.some((word) => fold(node.name).includes(word)) ||
    node.children.some((child) => words.some((word) => fold(child.name).includes(word)));
  const open = few || isFound || depth === 0 || inside.some((one) => one.open);
  return el("details", { className: node.type, open },
    el("summary", {}, el("span", { className: "name" }, node.name), " ", el("span", { className: "amount" },
      node.type === "chain" ? count(node.children.length, "macro", "macros") : "")),
    ...settingsOf(node, maps), ...notesOf(node), ...inside);
}

const nodeOf = (node, ...rest) => (node.type === "macro" ? macroOf(node, rest[0]) : branchOf(node, ...rest));

function messagesOf(pack, file) {
  const maps = new Map(pack.maps.map((map) => [map.id, map.name]));
  const parts = SECTIONS.filter(([field]) => file[field]?.children.length > 0);
  const words = wordsOf(at("query").value);
  const all = parts.flatMap(([field, title]) => [
    parts.length > 1 ? el("h3", {}, title) : null,
    ...file[field].children.map((node) => nodeOf(node, maps, words, 0, pack.chains <= 3))]);
  const box = el("div", {}, ...all);
  const toggle = el("button", { type: "button" });
  const closed = () => [...box.querySelectorAll("details")].filter((one) => !one.open);
  const name = () => { toggle.textContent = closed().length ? "Open all" : "Close all"; };
  toggle.addEventListener("click", () => {
    const open = closed().length > 0;
    for (const one of box.querySelectorAll("details")) one.open = open;
    name();
  });
  box.addEventListener("toggle", name, true);
  name();
  return [el("div", { className: "messages-head" }, el("h2", {}, "Every message in it"),
    box.querySelector("details") ? toggle : null), box];
}

function retry(text, action) {
  const button = el("button", { type: "button" }, "Try again");
  button.addEventListener("click", action);
  return el("p", { className: "notice", role: "alert" }, text, " ", button);
}

function showMessages(pack, place) {
  if (!contents.has(pack.id)) contents.set(pack.id, read(`packs/${pack.id}.json`));
  place.replaceChildren(el("p", {}, "Loading the messages..."));
  contents.get(pack.id).then((file) => place.replaceChildren(...messagesOf(pack, file))).catch((error) => {
    console.error(error);
    contents.delete(pack.id);
    place.replaceChildren(retry("The messages didn't load.", () => showMessages(pack, place)));
  });
}

function ratingText(pack) {
  const rating = ratingOf(pack, ratings);
  if (!rating) return ["Not rated yet"];
  const comments = `${REPOSITORY}/issues?q=${encodeURIComponent(`is:issue label:"${ratedLabel(pack.id)}"`)}`;
  return [`${starsOf(rating)}, from ${count(rating.votes, "player", "players")}`,
    ...(rating.comments > 0 ? [". ", el("a", { href: comments },
      `Read ${count(rating.comments, "comment", "comments")}`)] : [])];
}

function detailsOf(pack) {
  const file = `${REPOSITORY}/releases/download/${pack.id}-v${Number(pack.version)}/${pack.id}.json`;
  const report = `${REPOSITORY}/issues/new?template=report-a-pack.yml&pack=${pack.id}`;
  const rate = `${REPOSITORY}/issues/new?template=rate-a-pack.yml&pack=${pack.id}`;
  const messages = el("section", { className: "messages" });
  showMessages(pack, messages);
  return [
    el("h2", { tabIndex: -1 }, pack.name),
    el("p", { className: "by" }, `by ${pack.author} `, marksOf(pack)),
    el("p", { className: "description" }, pack.description),
    ...(pack.min_addon ? [el("p", { className: "needs" },
      `Needs Chat Messages ${pack.min_addon} or newer for its scheduled macros and their sounds.`)] : []),
    el("p", { className: "actions" }, el("a", { className: "button", href: file }, "Download"),
      el("a", { href: rate }, "Rate this pack"), el("a", { href: report }, "Report a problem")),
    el("details", { className: "how" }, el("summary", {}, "How to import the file"), el("ol", {},
      el("li", {}, "Put the downloaded file into ", el("code", {}, "addons\\GW2_Chat_Messages\\imports"),
        " in your Guild Wars 2 folder."),
      el("li", {}, "In the game, open the Chat Messages library and click Import and export, then Import..."),
      el("li", {}, "Choose the file and look at the preview. Nothing is added before you click Import selected."))),
    el("dl", {},
      ...fact("Type", TYPES[typeOf(pack)]), ...fact("Language", LANGUAGES[languageOf(pack)]),
      ...fact("Holds", [pack.chains ? count(pack.chains, "chain", "chains") : "", count(pack.macros, "macro", "macros")]
        .filter(Boolean).join(", ")),
      ...fact("Maps", pack.maps.map((map) => map.name || `map ${map.id}`).join(", ")),
      ...fact("Tags", pack.tags.join(", ")),
      ...fact("Version", `${pack.version}, from ${day(pack.updated)}`),
      ...fact("Rating", ...ratingText(pack)),
      ...fact("Downloads", `${downloadsOf(pack, ratings).toLocaleString("en")} (counted once a day)`),
      ...fact("Id", pack.id)),
    messages,
  ];
}

function showPack() {
  const id = chosenId();
  const pack = packs.find((one) => one.id === id);
  document.body.classList.toggle("reading", location.hash.startsWith("#pack="));
  document.title = pack ? `${pack.name} - Macro packs for Chat Messages` : "Macro packs for Chat Messages";
  const back = el("a", { className: "back", href: "#" }, "All packs");
  at("pack").replaceChildren(...(pack ? [back, ...detailsOf(pack)] :
    location.hash.startsWith("#pack=") ? [back, el("p", { className: "notice" },
      "This pack isn't in the library. It may have been taken down, or it was published a moment ago: then try again in a few minutes.")] :
      packs.length ? [el("p", { className: "hint" }, "Choose a pack to read every message in it.")] : []));
  for (const link of at("list").querySelectorAll("a")) {
    if (link.getAttribute("href") === `#pack=${id}`) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
  }
}

// --- Start ---

function restart() {
  shown = AT_ONCE;
  if (ready) showList();
}

let place = 0; // where the list was scrolled to: on a phone a pack takes its place

addEventListener("hashchange", () => {
  const was = document.body.classList.contains("reading");
  if (!was) place = scrollY;
  if (ready) showPack();
  if (!narrow.matches) {
    at("pack").scrollTop = 0;
  } else if (document.body.classList.contains("reading")) {
    scrollTo(0, 0);
    at("pack").querySelector("h2")?.focus({ preventScroll: true });
  } else if (was) {
    scrollTo(0, place);
  }
});

for (const [id, names] of [["type", TYPES], ["language", LANGUAGES]]) {
  at(id).append(...Object.entries(names).map(([value, text]) => el("option", { value }, text)));
}
at("query").addEventListener("input", restart);
for (const id of ["type", "language", "sort"]) at(id).addEventListener("change", restart);
at("more").addEventListener("click", () => {
  const first = shown;
  shown += AT_ONCE;
  showList();
  at("list").children[first]?.querySelector("a").focus();
});

async function start() {
  at("status").replaceChildren("Loading the packs...");
  try {
    const list = await read("packs.json");
    if (list.format !== FORMAT) throw new Error(`format ${list.format}`);
    // Without the numbers the packs are still worth showing.
    ratings = (await read("ratings.json").catch((error) => { console.error(error); return { packs: {} }; })).packs;
    packs = list.packs.filter((pack) => ID.test(pack.id));
    at("updated").replaceChildren(`List from ${day(list.updated)}, ${list.updated.slice(11, 16)} UTC.`);
  } catch (error) {
    console.error(error);
    at("status").replaceChildren(retry("The list of packs didn't load.", start));
    return;
  }
  ready = true;
  showList();
  showPack();
}

start();
