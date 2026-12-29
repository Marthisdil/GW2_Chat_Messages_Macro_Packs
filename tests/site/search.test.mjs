// SPDX-License-Identifier: LGPL-3.0-only
// node --test tests/site/*.test.mjs, or here: deno test --allow-read tests/site
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

// As text, because an older Node takes a .js file for CommonJS.
const code = readFileSync(new URL("../../site/search.js", import.meta.url), "utf8");
const { fold, matches, ratedLabel, ratingOf, sort, typeOf, languageOf } =
  await import("data:text/javascript;charset=utf-8," + encodeURIComponent(code));

const pack = (changes = {}) => ({
  id: "end-of-dragons", name: "End of Dragons", description: "Callouts for Cantha's big fights.",
  type: "metas", language: "en", tags: ["meta", "jade sea"], author: "Chat Messages", version: 1,
  added: "2026-12-25T14:00:00Z", updated: "2026-12-25T14:00:00Z", official: true, machine_translated: false,
  maps: [{ id: 1422, name: "Dragon's End" }, { id: 9, name: "" }], chains: 1, folders: 1, macros: 2,
  tree: { library: ["Thanks"], chains: [["f", "Meta trains", [["c", "The Battle for the Jade Sea", ["Formup", "Soo-Won"]]]]] },
  ...changes,
});
const all = { type: "", language: "" };
const find = (query, changes, filters = all) => matches(pack(changes), query, filters);

test("fold: case, accents and joined letters don't matter", () => {
  assert.equal(fold("metá"), fold("Meta"));
  assert.equal(fold("ÉQUIPE Straße Œuvre Ærø"), "equipe strasse oeuvre aero");
  assert.equal(fold("e\u0301"), "e");
  assert.equal(fold("团队 Ю"), "团队 ю");
});

test("nothing typed: every pack, and no reason", () => {
  for (const query of ["", "   "]) assert.deepEqual(find(query), { hit: true, why: "" });
});

test("a word is found anywhere", () => {
  for (const [query, why] of [
    ["dragons", ""], ["DRAG", ""], ["soo-won", 'macro "Soo-Won"'], ["thanks", 'macro "Thanks"'],
    ["battle", 'chain "The Battle for the Jade Sea"'], ["trains", 'folder "Meta trains"'],
    ["dragon's", 'map "Dragon\'s End"'], ["bosses", 'type "Metas and world bosses"'],
    ["cantha", "description"], ["messages", 'author "Chat Messages"'],
  ]) assert.deepEqual(find(query), { hit: true, why }, query);
  assert.deepEqual(find("jade", { tree: {} }), { hit: true, why: 'tag "jade sea"' });
});

test("every word has to be found, in any order", () => {
  assert.deepEqual(find("won dragons"), { hit: true, why: 'macro "Soo-Won"' });
  assert.deepEqual(find("sea battle"), { hit: true, why: 'chain "The Battle for the Jade Sea"' });
  assert.deepEqual(find("formup  thanks"), { hit: true, why: 'macro "Formup", macro "Thanks"' });
  assert.equal(find("dragons queensdale").hit, false);
});

test("a word isn't found across two names", () => {
  assert.equal(find("thanksmeta").hit, false);
  assert.equal(find('"').hit, false);
});

test("filters", () => {
  assert.equal(find("", {}, { type: "metas", language: "en" }).hit, true);
  assert.equal(find("", {}, { type: "raids", language: "" }).hit, false);
  assert.equal(find("", {}, { type: "", language: "de" }).hit, false);
  assert.equal(find("queensdale", {}, { type: "metas", language: "en" }).hit, false);
});

test("a type or a language that's newer than this page counts as Other", () => {
  for (const key of ["brand-new", "constructor", "__proto__"]) {
    assert.equal(typeOf({ type: key }), "other");
    assert.equal(languageOf({ language: key }), "other");
    assert.equal(find("", { type: key, language: key }, { type: "other", language: "other" }).hit, true);
  }
});

test("sort", () => {
  const some = [
    pack({ id: "b", name: "Bravo", added: "2026-12-27T00:00:00Z" }),
    pack({ id: "constructor", name: "alpha 10", added: "2026-12-26T00:00:00Z" }),
    pack({ id: "a", name: "Alpha 2", added: "2026-12-27T00:00:00Z" }),
    pack({ id: "z", name: "Zulu", added: "2026-12-28T00:00:00Z" }),
  ];
  const ratings = { z: { downloads: 3, votes: 1, average: 5, score: 4.1, comments: 0 }, b: { downloads: 20 },
    a: { downloads: 0, votes: 40, average: 4.6, score: 4.5, comments: 2 } };
  const ids = (how) => sort(some, ratings, how).map((one) => one.id).join(" ");
  assert.equal(ids("downloads"), "b z a constructor");
  assert.equal(ids("newest"), "z a b constructor");
  assert.equal(ids("name"), "a constructor b z");
  assert.equal(ids("best"), "a z constructor b", "without votes last, by name");
  assert.equal(some[0].id, "b", "the list itself stays as it is");
});

test("a pack without votes has no rating", () => {
  const rated = { downloads: 1, votes: 2, average: 4.5, score: 4, comments: 0 };
  const ratings = { "end-of-dragons": rated, b: { downloads: 3 } };
  assert.equal(ratingOf(pack(), ratings), rated);
  for (const id of ["b", "c", "constructor"]) assert.equal(ratingOf(pack({ id }), ratings), null);
});

test("the label of a pack's comments is cut as scripts/ratings.py cuts it", () => {
  assert.equal(ratedLabel("end-of-dragons"), "rated:end-of-dragons");
  assert.equal(ratedLabel("a".repeat(60)), "rated:" + "a".repeat(44));
});
