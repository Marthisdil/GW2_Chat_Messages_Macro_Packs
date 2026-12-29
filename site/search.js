// SPDX-License-Identifier: LGPL-3.0-only
// The search, the filters and the sorting. No page in here, so that it can be tested.

export const TYPES = {
  "metas": "Metas and world bosses", "raids": "Raids and strikes", "fractals": "Fractals", "dungeons": "Dungeons",
  "wvw": "WvW", "pvp": "PvP", "squad": "Squad leading", "guild": "Guild", "roleplay": "Roleplay",
  "fun": "Fun and greetings", "other": "Other"
};
export const LANGUAGES = {
  "en": "English", "de": "German", "fr": "French", "es": "Spanish", "zh": "Chinese", "other": "Other"
};

const JOINED = { ß: "ss", æ: "ae", œ: "oe", ø: "o", ð: "d", đ: "d", þ: "th", ł: "l" };

// Without case and accents.
export function fold(text) {
  return text.normalize("NFKD").toLowerCase().replace(/\p{M}+/gu, "").replace(/[ßæœøðđþł]/g, (char) => JOINED[char]);
}

export const typeOf = (pack) => (Object.hasOwn(TYPES, pack.type) ? pack.type : "other");
export const languageOf = (pack) => (Object.hasOwn(LANGUAGES, pack.language) ? pack.language : "other");

const KINDS = { f: "folder", c: "chain" };

function* namesIn(children) {
  for (const node of children) {
    if (typeof node === "string") {
      yield ["macro", node];
    } else {
      yield [KINDS[node[0]], node[1]];
      yield* namesIn(node[2]);
    }
  }
}

// What a pack is found by, [text, why], the best reasons first.
function textsOf(pack) {
  const names = Object.values(pack.tree).flatMap((children) => [...namesIn(children)]);
  const named = (kind) => names.filter(([one]) => one === kind);
  const quoted = [
    ...pack.maps.map((map) => ["map", map.name]), ...named("chain"), ...named("macro"), ...named("folder"),
    ...pack.tags.map((tag) => ["tag", tag]), ["author", pack.author], ["type", TYPES[typeOf(pack)]],
  ];
  return [[pack.name, ""], ...quoted.map(([kind, text]) => [text, `${kind} "${text}"`]),
    [pack.description, "description"]].map(([text, why]) => [fold(text), why]);
}

const known = new WeakMap(); // folding every name again for each key would be slow

export const wordsOf = (query) => fold(query).split(/\s+/).filter(Boolean);

// Whether every word is somewhere in the pack, and where, unless it's in the name.
export function matches(pack, query, filters) {
  const no = { hit: false, why: "" };
  if ((filters.type && filters.type !== typeOf(pack)) || (filters.language && filters.language !== languageOf(pack))) {
    return no;
  }
  if (!known.has(pack)) known.set(pack, textsOf(pack));
  const texts = known.get(pack);
  const left = wordsOf(query).filter((word) => !texts[0][0].includes(word));
  const together = texts.find(([text]) => left.every((word) => text.includes(word)));
  const found = together ? [together] : left.map((word) => texts.find(([text]) => text.includes(word)));
  if (found.includes(undefined)) return no;
  return { hit: true, why: [...new Set(found.map(([, why]) => why))].join(", ") };
}

export const downloadsOf = (pack, ratings) => (Object.hasOwn(ratings, pack.id) ? ratings[pack.id].downloads : 0);

// { votes, average, score, comments }, or null when nobody has rated it yet.
export const ratingOf = (pack, ratings) =>
  (Object.hasOwn(ratings, pack.id) && ratings[pack.id].votes > 0 ? ratings[pack.id] : null);

// The label of the ratings with a comment: scripts/ratings.py cuts it to GitHub's 50 characters too.
export const ratedLabel = (id) => `rated:${id}`.slice(0, 50);

const names = new Intl.Collator("en", { numeric: true });

// A new list: "downloads", "best", "newest" or "name". What's equal goes by name.
export function sort(packs, ratings, how) {
  const byName = (a, b) => names.compare(a.name, b.name);
  const score = (pack) => ratingOf(pack, ratings)?.score ?? 0;
  const orders = {
    best: (a, b) => score(b) - score(a) || byName(a, b),
    downloads: (a, b) => downloadsOf(b, ratings) - downloadsOf(a, ratings) || byName(a, b),
    newest: (a, b) => names.compare(b.added, a.added) || byName(a, b),
    name: byName,
  };
  return [...packs].sort(orders[how]);
}
