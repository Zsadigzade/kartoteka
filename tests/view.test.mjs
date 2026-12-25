import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { makeApp, toElement } from "../src/kartoteka/page/app.mjs";
import { emptyUi, errorText, lookup, view } from "../src/kartoteka/page/view.mjs";

const load = () => JSON.parse(readFileSync(new URL("fixtures/state.json", import.meta.url), "utf8"));
const ui = (more = {}) => ({ ...emptyUi(), state: load(), ...more });

// every element of the tree that passes the check
function all(node, pass, found = []) {
  if (!Array.isArray(node)) return found;
  if (typeof node[0] === "string" && pass(node)) found.push(node);
  for (const child of node.slice(typeof node[0] === "string" ? 2 : 0)) all(child, pass, found);
  return found;
}
const text = (node) => Array.isArray(node)
  ? node.slice(typeof node[0] === "string" ? 2 : 0).map(text).join(" ")
  : node === null || node === false || node === undefined ? "" : String(node);
const tags = (node, tag) => all(node, ([name]) => name === tag);
const did = (node, action) => all(node, ([, a]) => a["data-do"] === action);

test("first sight: drop zone, sample button and the live-mode sentence", () => {
  const state = load();
  state.files = [];
  state.clean = { members: [], enrolments: [], payments: [], questions: [], problems: [], rows: {} };
  const tree = view(ui({ state }));
  const input = tags(tree, "input").find(([, a]) => a.type === "file");
  assert.equal(input[1].accept, ".xlsx,.csv,.pdf");
  assert.ok(input[1].multiple);
  assert.match(text(tree), /Drop the club's files here/);
  assert.match(text(tree), /The demo replays saved answers\. New files need live mode\./);
  assert.equal(did(tree, "sample").length, 1);
});

test("the page says which card index is open, and every link of the sample asks for the sample", () => {
  assert.match(text(view(ui())), /Your club's card index/);
  assert.equal(did(view(ui()), "own").length, 0);
  const sample = view(ui({ state: { ...load(), sample: true } }));
  assert.match(text(sample), /every name here is made up/);
  assert.equal(did(sample, "own").length, 1);
  for (const [, a] of tags(sample, "a")) assert.match(a.href, /\.csv\?sample=1$/);
  assert.match(text(view(ui({ state: { ...load(), holds_sample: true } }))), /holds files of the made-up sample club/);
});

test("files show replay and undo; an undone file cannot be undone", () => {
  const tree = view(ui());
  assert.match(text(tree), /The demo replays saved answers\. New files need live mode\./);
  const items = all(tree, ([tag, a]) => tag === "li" && a.class?.startsWith("file"));
  assert.equal(items.length, 3);
  assert.doesNotMatch(text(items[0]), /replay/);
  assert.match(text(items[1]), /replay/);
  assert.match(text(items[2]), /undone/);
  assert.deepEqual(did(tree, "undo").map(([, a]) => a["data-arg"][0]), ["a", "b"]);
});

test("a value shows its file and cell, and the answer that decided it", () => {
  const base = ui();
  const amount = did(view(base), "proof").find(([, a]) => a["data-arg"] === "payments|p1|amount");
  assert.match(text(amount), /1\s200,00\sKč/);
  const open = text(view({ ...base, selected: "payments|p1|amount" }));
  assert.match(open, /platby\.xlsx/);
  assert.match(open, /\bC5\b/);
  const payer = text(view({ ...base, selected: "payments|p1|member" }));
  assert.match(payer, /Whose payment is this\?/);
  assert.match(payer, /Jan Novák, 2012-06-25/);
});

test("a cell proof marks the cell in its sheet", () => {
  const sha = "a".repeat(64);
  const rows = [[{ at: "B5", text: "2026-09-15" }, { at: "C5", text: "1 200,00" }]];
  const tree = view(ui({ selected: "payments|p1|amount", tables: { [`${sha}/Platby`]: { name: "Platby", kind: "grid", rows } } }));
  assert.deepEqual(tags(tree, "mark").map(text), ["1 200,00"]);
});

test("a PDF proof puts the box at the right percent", () => {
  const tree = view(ui({ selected: "members|0a1b2c3d4e5f|birth_date" }));
  const image = tags(tree, "img")[0];
  assert.equal(image[1].src, `/api/files/${"b".repeat(64)}/pages/1.png`);
  const box = all(tree, ([, a]) => a.class === "box")[0];
  assert.equal(box[1].style, "left:10%;top:15%;width:50%;height:3%");
  assert.match(text(tree), /prihlasky\.pdf/);
  assert.match(text(tree), /p1:L3/);
});

test("each question kind shows its choices", () => {
  const state = load();
  const tree = view(ui({ state, tab: "questions" }));
  assert.deepEqual(state.clean.questions.map((q) => q.kind).sort(), ["columns", "conflict", "date_order", "person", "rows"]);
  for (const question of state.clean.questions) {
    const form = tags(tree, "form").find(([, a]) => a["data-key"] === question.key);
    assert.match(text(form), new RegExp(question.text.replace("?", "\\?")));
    for (const choice of question.choices) {
      const radios = tags(form, "input").filter(([, a]) => a.name === `${question.key}:${choice.id}`);
      assert.deepEqual(radios.map(([, a]) => a.value), choice.options.map((o) => o.id));
      for (const option of choice.options) assert.ok(text(form).includes(option.label));
      assert.ok(did(form, "proof").length >= 1, question.kind);
    }
  }
  const answered = tags(tree, "input").filter(([, a]) => a.checked);
  assert.deepEqual(answered.map(([, a]) => a.value), ["0a1b2c3d4e5f"]);
});

test("Not imported lists unused rows, problems and what was not read", () => {
  const section = all(view(ui()), ([, a]) => a.id === "not-imported")[0];
  const words = text(section);
  assert.match(words, /Not imported/);
  assert.match(words, /question open/);
  assert.match(words, /total/i);
  assert.match(words, /column without a field: 2 rows/);
  assert.match(words, /page without text/);
  assert.doesNotMatch(words, /hidden sheet/); // that file is undone
});

test("CSV download for each table", () => {
  const links = tags(view(ui()), "a").filter(([, a]) => a.download !== undefined);
  assert.deepEqual(links.map(([, a]) => a.href),
    ["/api/export/members.csv", "/api/export/enrolments.csv", "/api/export/payments.csv"]);
});

test("accuracy: measure names as they come, n/a for none", () => {
  const accuracy = [
    { club: "dev-1", group: "development", system: "4", shares: { "silent errors": [1, 200] }, counts: { "wrong merges": 0 } },
    { club: "dev-1", group: "development", system: "1", shares: { "silent errors": null }, counts: { "wrong merges": 2 } },
  ];
  const words = text(view(ui({ tab: "accuracy", accuracy })));
  for (const word of ["silent errors", "wrong merges", "1/200", "n/a", "dev-1", "development"]) assert.ok(words.includes(word), word);
});

test("a name with <b> stays text", () => {
  const state = load();
  state.clean.members[0].fields.first_name.value = "<b>Jan</b>";
  const tree = view(ui({ state }));
  assert.equal(tags(tree, "b").length, 0);
  const made = [];
  const doc = {
    createElement: (tag) => ({ tag, children: [], setAttribute() {}, append(...c) { this.children.push(...c); } }),
    createTextNode: (value) => { made.push(value); return { value }; },
  };
  toElement(tree, doc);
  assert.ok(made.includes("<b>Jan</b>"));
  for (const file of ["app.mjs", "view.mjs"])
    assert.doesNotMatch(readFileSync(new URL(`../src/kartoteka/page/${file}`, import.meta.url), "utf8"), /innerHTML|outerHTML|insertAdjacentHTML/);
});

test("errors are plain sentences", () => {
  for (const status of [0, 403, 404, 409, 413, 422, 500]) {
    const sentence = errorText(status);
    assert.match(sentence, /^[A-Z].*\.$/);
    assert.doesNotMatch(sentence, /\d{3}/);
  }
  assert.match(errorText(413), /too big.*Add fewer files/);
  assert.match(errorText(422, "Two columns cannot both be the phone."), /Two columns cannot both be the phone\./);
  assert.doesNotMatch(errorText(422, [{ loc: ["body"] }]), /object|loc/);
});

test("lookup of a gone value is null", () => {
  assert.equal(lookup(load(), "members|nope|email"), null);
});

const reply = (status, body) => ({ ok: status < 300, status, json: async () => body });

// answers: "METHOD url" -> response or a thrown error
function server(routes) {
  const calls = [];
  const fetch = async (url, options = {}) => {
    const name = `${options.method ?? "GET"} ${url}`;
    calls.push({ name, body: options.body });
    const out = routes[name];
    if (out === undefined) throw new TypeError("fetch failed");
    return out;
  };
  return { calls, fetch };
}

test("drop five files: all go in one request, a refused one is named", async () => {
  const state = load();
  const { calls, fetch } = server({ "POST /api/files": reply(200, { state, refused: [{ name: "x.txt", reason: "x.txt: only .xlsx, .csv and .pdf files can be read" }] }) });
  const app = makeApp({ fetch, draw() {} });
  await app.upload([1, 2, 3, 4, 5].map((n) => new File(["a"], `${n}.csv`)));
  assert.equal(calls[0].body.getAll("files").length, 5);
  assert.equal(app.ui.state, state);
  assert.match(text(view(app.ui)), /x\.txt: only \.xlsx/);
});

for (const [status, name] of [[404, "unknown"], [409, "gone question"], [422, "refused answer"], [403, "foreign origin"], [0, "dead server"]]) {
  test(`${name}: a plain sentence, and the picked answer stays`, async () => {
    const state = load();
    const key = "80a659cbb565";
    const routes = { "GET /api/state": reply(200, load()) };
    if (status) routes["POST /api/answers"] = reply(status, { detail: status === 422 ? "One field, two columns." : "x" });
    else delete routes["GET /api/state"];
    const app = makeApp({ fetch: server(routes).fetch, draw() {} });
    Object.assign(app.ui, { state, tab: "questions" });
    app.pick(key, "3", "member.phone");
    await app.answer(key);
    const tree = view(app.ui);
    assert.ok(text(tree).includes(errorText(status, status === 422 ? "One field, two columns." : "x")));
    const picked = tags(tree, "input").find(([, a]) => a.name === `${key}:3` && a.value === "member.phone");
    assert.ok(picked[1].checked);
    assert.equal(app.ui.busy, false);
  });
}

test("a gone question: the message keeps what was picked", async () => {
  const later = load();
  later.clean.questions = [];
  const { fetch } = server({ "POST /api/answers": reply(409, {}), "GET /api/state": reply(200, later) });
  const app = makeApp({ fetch, draw() {} });
  Object.assign(app.ui, { state: load(), tab: "questions" });
  app.pick("80a659cbb565", "3", "member.phone");
  await app.answer("80a659cbb565");
  assert.match(text(view(app.ui)), /You had picked: Kontakt: Phone\./);
});

test("answer and undo send what the API expects", async () => {
  const state = load();
  const { calls, fetch } = server({ "POST /api/answers": reply(200, state), [`POST /api/files/${"a".repeat(64)}/undo`]: reply(200, state) });
  const app = makeApp({ fetch, draw() {} });
  app.ui.state = load();
  app.pick("80a659cbb565", "3", "nothing");
  await app.answer("80a659cbb565");
  await app.undo("a".repeat(64));
  assert.deepEqual(JSON.parse(calls[0].body), { key: "80a659cbb565", value: { 3: "nothing" } });
  assert.equal(calls[1].name, `POST /api/files/${"a".repeat(64)}/undo`);
});

test("an unfinished answer is not sent", async () => {
  const { calls, fetch } = server({});
  const app = makeApp({ fetch, draw() {} });
  app.ui.state = load();
  await app.answer("80a659cbb565");
  assert.equal(calls.length, 0);
  assert.match(app.ui.cardErrors["80a659cbb565"], /Pick/);
});

test("40 questions and none", () => {
  const state = load();
  const one = state.clean.questions[0];
  state.clean.questions = Array.from({ length: 40 }, (_, i) => ({ ...one, key: `k${i}` }));
  assert.equal(tags(view(ui({ state, tab: "questions" })), "form").length, 40);
  state.clean.questions = [];
  assert.match(text(view(ui({ state, tab: "questions" }))), /No questions/);
});

test("a second drop while the first is read is not ignored in silence", async () => {
  let finish;
  let posts = 0;
  const app = makeApp({ fetch: () => { posts++; return new Promise((done) => { finish = done; }); }, draw() {} });
  const first = app.upload([new File(["a"], "a.csv")]);
  await app.upload([new File(["b"], "b.csv"), new File(["c"], "c.csv")]);
  assert.equal(posts, 1);
  assert.match(app.ui.message, /Not added: b\.csv, c\.csv\./);
  finish(reply(200, { state: load(), refused: [] }));
  await first;
  assert.match(text(view(app.ui)), /Not added: b\.csv, c\.csv\./);
});

test("the note about a second drop stays when the first upload fails", async () => {
  let fail;
  const app = makeApp({ fetch: () => new Promise((_, no) => { fail = no; }), draw() {} });
  const first = app.upload([new File(["a"], "a.csv")]);
  await app.upload([new File(["b"], "b.csv")]);
  fail(new TypeError("fetch failed"));
  await first;
  assert.match(app.ui.message, /is not answering.*Not added: b\.csv\./);
});

test("history says that its times are UTC", () => {
  assert.match(text(view(ui())), /2026-12-24 10:01 UTC by/);
});

test("a card nobody waits for does not count zero rows", () => {
  const state = load();
  state.clean.questions.forEach((q) => { q.rows = 0; });
  const words = text(view(ui({ state, tab: "questions" })));
  assert.doesNotMatch(words, /\b0 rows/);
  assert.match(words, /No row is waiting for this\./);
});

test("a CSV place is a line and a column, without the table name csv", () => {
  const state = load();
  const file = state.files.find((f) => f.active);
  file.name = "oddil.csv";
  state.clean.rows[file.sha] = [{ table: "csv", row: "4", kind: "waiting", reason: "" }];
  file.not_read = [];
  const value = state.clean.payments[0].fields.amount;
  Object.assign(value.proofs[0], { file_name: "oddil.csv", table: "csv", at: "L10:3", page: null, box: null });
  const words = text(view(ui({ state, selected: `payments|${state.clean.payments[0].id}|amount` })));
  assert.match(words, /oddil\.csv\s+line 10, column 3/);
  assert.match(words, /Line 4: Waiting/);
  assert.doesNotMatch(words, /\bcsv,|L10:3\b(?!\))/);
});

test("a question about whose payment it is suggests nobody", () => {
  const state = load();
  const asked = state.clean.questions.find((q) => q.kind === "person");
  state.clean.questions = [{ ...asked, answer: null }];
  const tagged = (suggest) => {
    state.clean.questions[0].suggest = suggest;
    return all(view(ui({ state, tab: "questions" })), ([, a]) => a.class === "tag")
      .filter((node) => text(node) === "suggested").length;
  };
  assert.equal(tagged(true), 1);
  assert.equal(tagged(false), 0);
});

test("accuracy: systems by their short names, hidden clubs first", () => {
  const line = (club, group) => ({ club, group, system: 2, shares: {}, counts: {} });
  const words = text(view(ui({ tab: "accuracy", accuracy: [line("dev-1", "development"), line("heldout-1", "generated")] })));
  assert.match(words, /2 one prompt with all rows/);
  assert.ok(words.indexOf("heldout-1") < words.indexOf("dev-1"));
});

test("the source of an option whose id holds the separator", () => {
  const state = load();
  const question = state.clean.questions.find((q) => q.choices[0].options.some((o) => o.cells.length));
  const [choice] = question.choices;
  const option = choice.options.find((o) => o.cells.length);
  option.id = "Jan|Novák 100%"; // a disputed name's option is "First|Last"
  const button = all(view(ui({ state, tab: "questions" })), ([, a]) => a["data-do"] === "proof")
    .find(([, a]) => a.id === `o-${question.key}-${choice.id}-${option.id}`);
  assert.equal(lookup(state, button[1]["data-arg"])?.proofs, option.cells);
});
