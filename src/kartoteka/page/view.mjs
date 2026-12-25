// Pure functions from the page's state to nested arrays [tag, attributes, ...children]. No DOM here.

export const emptyUi = () => ({
  state: null, tab: "data", selected: null, tables: {}, drafts: {}, cardErrors: {},
  refused: [], message: "", accuracy: null, accuracyError: "", busy: false,
});

// a child is text, an element, or a list of children (an element has a tag and then an attributes object)
const isElement = (c) => typeof c[0] === "string" && c[1]?.constructor === Object;
const flatten = (c) => c === null || c === undefined || c === false || c === "" ? []
  : Array.isArray(c) && !isElement(c) ? c.flatMap(flatten) : [c];
const h = (tag, attrs, ...children) => [tag, attrs, ...flatten(children)];

const TABS = [["data", "Data"], ["questions", "Questions"], ["accuracy", "Accuracy"]];
const COLUMNS = {
  members: [["first_name", "First name"], ["last_name", "Last name"], ["birth_date", "Born"], ["email", "E-mail"],
    ["phone", "Phone"], ["guardian_name", "Guardian"], ["guardian_phone", "Guardian phone"]],
  enrolments: [["member", "Member"], ["team", "Team"]],
  payments: [["member", "Member"], ["paid_on", "Paid on"], ["amount", "Amount"]],
};
const TITLES = { members: "Members", enrolments: "Teams", payments: "Payments" };
const KINDS = { waiting: "Waiting", skipped: "Left out by you", total: "Total", note: "Note", title: "Title", header: "Header" };

export function errorText(status, detail) {
  if (status === 0) return "The program is not answering. Check that it is still running, then try again.";
  if (status === 403) return "The program refused this page. Open it again from the address the program printed.";
  if (status === 404) return "That is not there any more. Reload the page.";
  if (status === 409) return "That question is no longer open, so nothing was saved.";
  if (status === 413) return "These files are too big to add at once, so nothing was saved. Add fewer files at a time.";
  if (status === 422) return typeof detail === "string" && detail ? `${detail.replace(/\.?$/, ".")}` : "That answer cannot be used. Change it and save again.";
  return "Something went wrong in the program. Nothing was saved. Try again.";
}

const count = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;

const money = (hellers) => {
  const whole = String(Math.floor(hellers / 100)).replace(/\B(?=(\d{3})+$)/g, "\u00a0");
  return `${whole},${String(hellers % 100).padStart(2, "0")}\u00a0Kč`;
};

// a CSV address is L12:3, and the reader calls its one table "csv": neither means anything to a person
const place = (at) => at.replace(/^L(\d+):(\d+)$/, "line $1, column $2");
const isCsv = (fileName) => /\.csv$/i.test(fileName);

function nameOf(state, id) {
  const fields = state.clean.members.find((m) => m.id === id)?.fields;
  return fields ? `${fields.first_name?.value ?? ""} ${fields.last_name?.value ?? ""}`.trim() : id;
}

function show(state, field, value) {
  if (field === "member") return nameOf(state, value);
  return field === "amount" ? money(value) : String(value);
}

// which history a request means: the sample club has its own
export const which = (state) => (state?.sample ? "?sample=1" : "");

// ref: "members|id|field", "choice|key|choiceId", "option|key|choiceId|optionId" or "problem|index"
// each part is encoded: a disputed name's option id is "First|Last"
const toRef = (...parts) => parts.map(encodeURIComponent).join("|");

export function lookup(state, ref) {
  if (!ref) return null;
  const [kind, a, b, c] = ref.split("|").map(decodeURIComponent);
  if (kind === "problem") {
    const problem = state.clean.problems[Number(a)];
    return problem ? { title: problem.reason, proofs: problem.cells, answers: [] } : null;
  }
  if (kind === "choice" || kind === "option") {
    const choice = state.clean.questions.find((q) => q.key === a)?.choices.find((x) => x.id === b);
    const found = kind === "choice" ? choice : choice?.options.find((o) => o.id === c);
    return found ? { title: found.label, proofs: found.cells, answers: [] } : null;
  }
  const record = state.clean[kind]?.find((r) => r.id === a);
  const value = record?.fields[b];
  if (!value) return null;
  const label = COLUMNS[kind].find(([name]) => name === b)?.[1] ?? b;
  return { title: `${label}: ${show(state, b, value.value)}`, proofs: value.proofs, answers: value.answers };
}

const picks = (question, value) => question.choices.filter((c) => value?.[c.id] !== undefined)
  .map((c) => `${c.label}: ${c.options.find((o) => o.id === value[c.id])?.label ?? value[c.id]}`);
export { picks };

const proofButton = (ref, words, id, attrs = {}) =>
  h("button", { type: "button", "data-do": "proof", "data-arg": ref, id, ...attrs }, words);

function drop(ui, big) {
  return h("section", { class: big ? "drop big" : "drop", "aria-label": "Add files" },
    big && h("h2", {}, "Drop the club's files here"),
    big && h("p", {}, "Member list, section lists, payments and filled-in forms. You get back members, teams and payments, and every value shows where it came from."),
    h("label", { class: "button primary" },
      h("input", { type: "file", id: "files", multiple: true, accept: ".xlsx,.csv,.pdf", "data-change": "upload", disabled: ui.busy }),
      big ? "Choose files" : "Add files"),
    h("p", { class: "quiet" }, "The demo replays saved answers. New files need live mode."),
    big && h("p", { class: "quiet" }, "Excel (.xlsx), CSV or PDF, up to 10 MB each."),
    !ui.state.files.some((f) => f.active) &&
      h("button", { type: "button", "data-do": "sample", id: "sample", disabled: ui.busy }, "Try the sample club"));
}

function files(ui) {
  const { state } = ui;
  return h("aside", { class: "files", "aria-labelledby": "files-title" },
    h("h2", { id: "files-title", tabindex: "-1" }, "Files"),
    drop(ui, false),
    h("ul", {}, state.files.map((file) =>
      h("li", { class: file.active ? "file" : "file off" },
        h("span", { class: "name" }, file.name),
        h("span", { class: "quiet" }, `${count(file.rows_read, "row")} read`,
          file.replayed && [", ", h("span", { class: "tag" }, "replay")],
          !file.active && ", undone. Add it again to bring it back."),
        file.active && h("button", { type: "button", "data-do": "undo", "data-arg": file.sha, id: `undo-${file.sha}`, "aria-label": `Undo ${file.name}`, disabled: ui.busy }, "Undo")))),
    state.history.length > 0 && h("details", { id: "history", "data-keep": "history" },
      h("summary", {}, "History"),
      h("ol", { class: "history" }, state.history.map((e) =>
        h("li", {}, e.text, h("span", { class: "quiet" }, ` ${e.at.slice(0, 16).replace("T", " ")} UTC by ${e.actor}`))))));
}

function table(state, name) {
  const records = state.clean[name];
  return h("section", { "aria-labelledby": `${name}-title` },
    h("div", { class: "bar" },
      h("h3", { id: `${name}-title` }, `${TITLES[name]} (${records.length})`),
      h("a", { class: "button", href: `/api/export/${name}.csv${which(state)}`, download: "" }, "Download CSV")),
    records.length === 0 ? h("p", { class: "quiet" }, "Nothing here yet.") :
      h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": `${TITLES[name]} table` },
        h("table", {},
          h("thead", {}, h("tr", {}, COLUMNS[name].map(([, label]) => h("th", { scope: "col" }, label)))),
          h("tbody", {}, records.map((record) => h("tr", {}, COLUMNS[name].map(([field]) => {
            const value = record.fields[field];
            const ref = toRef(name, record.id, field);
            return h("td", { class: field === "amount" ? "number" : /date|phone|paid_on/.test(field) ? "fixed" : undefined },
              value && proofButton(ref, show(state, field, value.value), `v-${ref}`, { class: "value" }));
          })))))));
}

function notImported(state) {
  const active = state.files.filter((f) => f.active);
  const order = Object.keys(KINDS);
  return h("section", { id: "not-imported", "aria-labelledby": "not-title" },
    h("h3", { id: "not-title" }, "Not imported"),
    state.clean.problems.length > 0 && h("ul", { class: "problems" }, state.clean.problems.map((problem, i) =>
      h("li", {}, problem.reason, " ", problem.cells.length > 0 &&
        proofButton(`problem|${i}`, `Show ${problem.cells[0].file_name} ${place(problem.cells[0].at)}`, `problem-${i}`, { class: "link" })))),
    active.map((file) => {
      const rows = (state.clean.rows[file.sha] ?? []).filter((r) => r.kind !== "used")
        .sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind));
      if (!rows.length && !file.not_read.length) return null;
      const waiting = rows.filter((r) => r.kind === "waiting").length;
      return h("details", { id: `left-${file.sha}`, "data-keep": `left-${file.sha}` },
        h("summary", {}, `${file.name}: ${count(rows.length, "row")} not used, ${waiting} of them waiting`,
          file.not_read.length > 0 && `, ${count(file.not_read.length, "part")} not read`),
        h("ul", {},
          file.not_read.map((n) => h("li", {}, ["Not read", [!isCsv(file.name) && n.table, place(n.at)].filter(Boolean).join(", "), n.reason].filter(Boolean).join(": "))),
          rows.map((r) => {
            const where = isCsv(file.name) ? `Line ${r.row}` : `${r.table}, ${r.row.startsWith("p") ? "line" : "row"} ${r.row}`;
            return h("li", {}, `${where}: ${KINDS[r.kind]}`, r.reason && `, ${r.reason}`);
          })));
    }),
    !state.clean.problems.length && !active.some((f) => f.not_read.length || (state.clean.rows[f.sha] ?? []).some((r) => r.kind !== "used"))
      && h("p", { class: "quiet" }, "Every row was used."));
}

function evidence(ref, cells, id) {
  if (!cells.length) return null;
  const first = cells[0];
  const words = cells.length === 1 ? `${first.raw} (${first.file_name} ${place(first.at)})` : `Show ${cells.length} source cells`;
  return proofButton(ref, words, id, { class: "link" });
}

function card(ui, question) {
  const { key } = question;
  const picked = { ...question.answer, ...ui.drafts[key] };
  return h("form", { class: "card", "data-key": key, id: `q-${key}`, "aria-labelledby": `qt-${key}` },
    h("h3", { id: `qt-${key}` }, question.text),
    h("p", { class: "quiet" }, question.rows === 0 ? "No row is waiting for this."
      : question.rows === 1 ? "1 row depends on this." : `${question.rows} rows depend on this.`),
    question.choices.map((choice) => h("fieldset", {},
      h("legend", {}, choice.label),
      evidence(toRef("choice", key, choice.id), choice.cells, `c-${key}-${choice.id}`),
      choice.options.map((option, i) => h("div", { class: "option" },
        h("label", {},
          h("input", { type: "radio", id: `r-${key}-${choice.id}-${option.id}`, name: `${key}:${choice.id}`, value: option.id,
            "data-change": "pick", "data-key": key, "data-choice": choice.id, checked: picked[choice.id] === option.id }),
          h("span", {}, option.label),
          i === 0 && question.suggest !== false && h("span", { class: "tag" }, "suggested")),
        option.cells.length > 0 && proofButton(toRef("option", key, choice.id, option.id), "see source",
          `o-${key}-${choice.id}-${option.id}`, { class: "link", "aria-label": `See source for ${option.label}` }))))),
    ui.cardErrors[key] && h("p", { class: "error" }, ui.cardErrors[key]),
    h("button", { type: "submit", class: "primary", id: `save-${key}`, disabled: ui.busy },
      question.answer ? "Change answer" : "Save answer"));
}

function questions(ui) {
  const all = ui.state.clean.questions;
  const open = all.filter((q) => !q.answer);
  const done = all.filter((q) => q.answer);
  return [
    open.length === 0 && h("p", {}, done.length ? "No questions left." : "No questions. The tool asks here when it is not sure."),
    open.map((q) => card(ui, q)),
    done.length > 0 && [h("h3", { class: "group" }, `Answered (${done.length})`), done.map((q) => card(ui, q))],
  ];
}

// as the README's table names them (evals/run.py)
const SYSTEMS = {
  1: "header matching, first option", 2: "one prompt with all rows", 3: "this tool, first option",
  4: "this tool, before answers", 5: "this tool, after true answers",
};

function accuracy(ui) {
  if (ui.accuracyError) return h("p", { class: "error" }, ui.accuracyError);
  if (ui.accuracy === null) return h("p", { class: "quiet" }, "Loading the results.");
  if (!ui.accuracy.length) return h("p", {}, "No results yet.");
  const own = (r) => r.group === "development"; // the hidden clubs come first
  const clubs = [...new Set([...ui.accuracy].sort((a, b) => own(a) - own(b)).map((r) => r.club))];
  return clubs.map((club) => {
    const results = ui.accuracy.filter((r) => r.club === club);
    const measures = (part) => [...new Set(results.flatMap((r) => Object.keys(r[part])))];
    const line = (part, name) => h("tr", {}, h("th", { scope: "row" }, name), results.map((r) => {
      const value = r[part][name];
      return h("td", { class: "number" }, value === null || value === undefined ? "n/a" : part === "shares" ? value.join("/") : String(value));
    }));
    return h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": `Results for ${club}` },
      h("table", {},
        h("caption", {}, `${club} (${results[0].group})`),
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Measure"), results.map((r) => h("th", { scope: "col", class: "number" }, `${r.system} ${SYSTEMS[r.system]}`)))),
        h("tbody", {}, measures("shares").map((n) => line("shares", n)), measures("counts").map((n) => line("counts", n)))));
  });
}

// a few rows around the cell, with the letters and numbers the address uses
function excerpt(proof, table) {
  const found = table.rows.findIndex((row) => row.some((cell) => cell.at === proof.at));
  if (found < 0) return null;
  const column = (at) => (at.includes(":") ? `column ${at.split(":")[1]}` : at.replace(/\d+$/, ""));
  const number = (at) => (at.includes(":") ? at.split(":")[0].slice(1) : at.replace(/^[A-Z]+/, ""));
  const rows = table.rows.slice(Math.max(0, found - 3), found + 3);
  return h("div", { class: "scroll sheet", tabindex: "0", role: "region", "aria-label": `Part of ${isCsv(proof.file_name) ? proof.file_name : proof.table}` },
    h("table", {},
      h("thead", {}, h("tr", {}, h("th", {}, h("span", { class: "hidden" }, "Row")), rows[0].map((c) => h("th", { scope: "col" }, column(c.at))))),
      h("tbody", {}, rows.map((row) => h("tr", {}, h("th", { scope: "row" }, number(row[0].at)),
        row.map((cell) => (cell.at === proof.at ? h("td", { class: "hit" }, h("mark", {}, cell.text)) : h("td", {}, cell.text))))))));
}

function source(ui, proof) {
  const pdf = proof.page && proof.box;
  const loaded = ui.tables[`${proof.sha}/${proof.table}`];
  const percent = (part) => `${Math.round(part * 1000) / 10}%`;
  const [left, top, right, bottom] = proof.box ?? [];
  return h("li", {},
    h("p", { class: "where" }, h("strong", {}, proof.file_name), " ",
      proof.at === "sheet name" ? "name of the sheet"
        : isCsv(proof.file_name) ? place(proof.at) : `${proof.table}, ${pdf ? "line" : "cell"} ${proof.at}`),
    h("p", { class: "raw" }, "In the file: ", h("strong", {}, proof.raw)),
    pdf ? h("div", { class: "page" },
      h("img", { src: `/api/files/${proof.sha}/pages/${proof.page}.png${which(ui.state)}`, alt: `Page ${proof.page} of ${proof.file_name} with the line marked` }),
      h("span", { class: "box", style: `left:${percent(left)};top:${percent(top)};width:${percent(right - left)};height:${percent(bottom - top)}` }))
      : loaded?.error ? h("p", { class: "error" }, loaded.error)
        : loaded ? excerpt(proof, loaded) : null);
}

function proofPanel(ui) {
  const found = lookup(ui.state, ui.selected);
  const answered = (found?.answers ?? []).map((key) => ui.state.clean.questions.find((q) => q.key === key)).filter(Boolean);
  return h("aside", { class: found ? "proof open" : "proof", "aria-labelledby": "proof-title" },
    h("div", { class: "bar" },
      h("h2", { id: "proof-title", tabindex: "-1" }, "Source"),
      found && h("button", { type: "button", "data-do": "close", id: "close" }, "Close")),
    !found ? h("p", { class: "quiet" }, "Select a value to see the file and cell it came from.") : [
      h("p", { class: "title" }, found.title),
      h("ul", {}, found.proofs.map((proof) => source(ui, proof))),
      answered.length > 0 && [h("h3", {}, "Decided by your answer"),
        h("ul", {}, answered.map((q) => h("li", {}, q.text, " ", picks(q, q.answer).join("; "))))],
    ]);
}

export function view(ui) {
  const messages = h("div", { class: "messages" },
    ui.message && h("p", { class: "error" }, ui.message, " ",
      !ui.state && h("button", { type: "button", "data-do": "reload", id: "reload" }, "Try again")),
    ui.refused.length > 0 && h("div", { class: "error" },
      h("p", {}, "Not added:"),
      h("ul", {}, ui.refused.map((r) => h("li", {}, r.reason)))),
    ui.busy && h("p", { class: "busy" }, "Working."));
  const head = h("header", {}, h("h1", {}, "Kartoteka"),
    h("p", { class: "quiet" }, ui.state?.sample ? "The made-up sample club" : "Your club's card index"),
    ui.state?.sample && [
      h("p", { class: "error" }, "You are looking at the sample: every name here is made up. Files you add go into your own card index, not into this one."),
      h("button", { type: "button", "data-do": "own", id: "own", disabled: ui.busy }, "Close the sample")],
    ui.state?.holds_sample && h("p", { class: "error" },
      "Your card index holds files of the made-up sample club. Its names are mixed into your tables. Press Undo on those files before you add your own."));
  if (!ui.state) return h("div", { class: "app" }, head, h("main", {}, messages));

  const empty = ui.state.files.length === 0;
  const open = ui.state.clean.questions.filter((q) => !q.answer).length;
  const panel = ui.tab === "questions" ? questions(ui)
    : ui.tab === "accuracy" ? accuracy(ui)
      : empty ? h("p", { class: "quiet" }, "The members, teams and payments will be listed here.")
        : [Object.keys(COLUMNS).map((name) => table(ui.state, name)), notImported(ui.state)];

  return h("div", { class: empty ? "app empty" : "app" }, head,
    !empty && files(ui),
    h("main", {},
      messages,
      empty && drop(ui, true),
      h("div", { role: "tablist", "aria-label": "Views" }, TABS.map(([id, label]) =>
        h("button", { type: "button", role: "tab", id: `tab-${id}`, "data-do": "tab", "data-arg": id,
          "aria-selected": String(ui.tab === id), "aria-controls": "panel", tabindex: ui.tab === id ? "0" : "-1" },
        label, id === "questions" && open > 0 && h("span", { class: "count" }, ` ${open}`)))),
      h("div", { role: "tabpanel", id: "panel", "aria-labelledby": `tab-${ui.tab}` }, panel)),
    !empty && proofPanel(ui));
}
