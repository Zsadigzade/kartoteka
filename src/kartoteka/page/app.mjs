// Calls the API and turns view()'s arrays into elements. File text only ever becomes text nodes.
import { emptyUi, errorText, lookup, picks, view, which } from "./view.mjs";

export function toElement(node, doc) {
  if (!Array.isArray(node)) return doc.createTextNode(String(node));
  const [tag, attrs, ...children] = node;
  const element = doc.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === false || value === undefined || value === null) continue;
    element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.map((child) => toElement(child, doc)));
  return element;
}

export function makeApp({ fetch, draw }) {
  const ui = emptyUi();

  async function call(url, options) {
    let response;
    try {
      response = await fetch(url, options);
    } catch {
      throw { status: 0 };
    }
    const body = await response.json().catch(() => null);
    if (!response.ok || body === null) throw { status: response.status, detail: body?.detail };
    return body;
  }
  const say = (error) => errorText(error.status, error.detail);

  // one change at a time: the state that comes back replaces the old one
  // a failed request keeps the note about files dropped while it ran
  async function change(work, failed = (error) => { ui.message = `${say(error)} ${ui.message}`.trim(); }) {
    if (ui.busy) return;
    Object.assign(ui, { busy: true, message: "", refused: [], cardErrors: {} });
    draw();
    try {
      await work();
    } catch (error) {
      await failed(error);
    }
    ui.busy = false;
    draw();
  }

  // the other history: nothing picked, drafted or loaded in this one carries over
  function show(state) {
    if (ui.state && ui.state.sample !== state.sample) Object.assign(ui, { selected: null, drafts: {}, tables: {} });
    ui.state = state;
  }

  async function reload() {
    try {
      show(await call(`/api/state${which(ui.state)}`));
    } catch (error) {
      ui.message ||= say(error);
    }
    draw();
  }

  const added = (result) => { show(result.state); ui.refused = result.refused; };

  return {
    ui,
    load: () => { ui.message = ""; return reload(); },
    upload(list) {
      if (!list.length) return;
      if (ui.busy) {
        ui.message = `The program was still busy. Not added: ${list.map((f) => f.name).join(", ")}. Please add again.`;
        return draw();
      }
      const form = new FormData();
      for (const file of list) form.append("files", file);
      return change(async () => added(await call("/api/files", { method: "POST", body: form })));
    },
    sample: () => change(async () => added(await call("/api/sample", { method: "POST" }))),
    own: () => change(async () => show(await call("/api/state"))),
    undo: (sha) => change(async () => { ui.state = await call(`/api/files/${sha}/undo${which(ui.state)}`, { method: "POST" }); },
      async (error) => { ui.message = say(error); if (error.status === 404) await reload(); }),
    pick(key, choice, option) {
      (ui.drafts[key] ??= {})[choice] = option;
    },
    answer(key) {
      const question = ui.state.clean.questions.find((q) => q.key === key);
      if (!question) return;
      const value = { ...question.answer, ...ui.drafts[key] };
      if (question.choices.some((c) => value[c.id] === undefined)) {
        ui.cardErrors = { [key]: "Pick an option for every line, then save." };
        return draw();
      }
      return change(async () => {
        ui.state = await call(`/api/answers${which(ui.state)}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key, value }) });
        delete ui.drafts[key];
      }, async (error) => {
        if (error.status !== 409 && error.status !== 404) {
          ui.cardErrors = { [key]: say(error) };
          return;
        }
        ui.message = say(error);
        await reload();
        if (!ui.state.clean.questions.some((q) => q.key === key))
          ui.message += ` You had picked: ${picks(question, value).join("; ")}.`;
        else Object.assign(ui, { message: "", cardErrors: { [key]: say(error) } });
      });
    },
    async tab(name) {
      ui.tab = name;
      draw();
      if (name !== "accuracy") return;
      try {
        ui.accuracy = await call("/api/accuracy");
        ui.accuracyError = "";
      } catch (error) {
        if (error.status === 404) ui.accuracy = [];
        else ui.accuracyError = say(error);
      }
      draw();
    },
    async select(ref) {
      ui.selected = ref;
      draw();
      for (const proof of lookup(ui.state, ref)?.proofs ?? []) {
        const name = `${proof.sha}/${proof.table}`;
        if (proof.box || proof.at === "sheet name" || (ui.tables[name] && !ui.tables[name].error)) continue;
        try {
          ui.tables[name] = await call(`/api/files/${proof.sha}/tables/${encodeURIComponent(proof.table)}${which(ui.state)}`);
        } catch (error) {
          ui.tables[name] = { error: say(error) };
        }
        draw();
      }
    },
  };
}

function start() {
  const root = document.getElementById("root");
  const status = document.getElementById("status");
  let opener = null;

  const app = makeApp({
    fetch: (url, options) => fetch(url, options),
    draw() {
      const focused = document.activeElement?.id;
      const opened = new Set([...root.querySelectorAll("details[open]")].map((d) => d.id));
      root.replaceChildren(toElement(view(app.ui), document));
      for (const id of opened) document.getElementById(id)?.setAttribute("open", "");
      if (focused) document.getElementById(focused)?.focus({ preventScroll: true });
      const spoken = [app.ui.message, ...Object.values(app.ui.cardErrors), ...app.ui.refused.map((r) => r.reason)].join(" ");
      if (status.textContent !== spoken) status.textContent = spoken;
    },
  });

  function close() {
    app.ui.selected = null;
    app.select(null);
    document.getElementById(opener)?.focus();
  }

  root.addEventListener("click", (event) => {
    const target = event.target.closest("[data-do]");
    if (!target) return;
    const { do: action, arg } = target.dataset;
    if (action === "proof") {
      opener = target.id;
      // the cell may be off to the side of a wide sheet
      app.select(arg).then(() => {
        const sheet = root.querySelector(".sheet");
        const hit = sheet?.querySelector(".hit");
        if (hit) sheet.scrollLeft = hit.offsetLeft - sheet.clientWidth / 2;
      });
      document.getElementById("proof-title")?.focus({ preventScroll: true });
    } else if (action === "close") close();
    else if (action === "tab") app.tab(arg);
    else if (action === "undo") app.undo(arg);
    else if (action === "sample") app.sample();
    else if (action === "own") app.own();
    else if (action === "reload") app.load();
  });
  root.addEventListener("change", (event) => {
    const { change, key, choice } = event.target.dataset;
    if (change === "upload") app.upload([...event.target.files]);
    else if (change === "pick") app.pick(key, choice, event.target.value);
  });
  root.addEventListener("submit", (event) => {
    event.preventDefault();
    app.answer(event.target.dataset.key);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && app.ui.selected) return close();
    const tab = event.target.closest?.('[role="tab"]');
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!tab || !step) return;
    event.preventDefault();
    const tabs = [...root.querySelectorAll('[role="tab"]')];
    const next = tabs[(tabs.indexOf(tab) + step + tabs.length) % tabs.length];
    next.focus();
    app.tab(next.dataset.arg);
  });
  // a file dropped anywhere is added, and never replaces the page
  window.addEventListener("dragover", (event) => {
    event.preventDefault();
    document.body.classList.add("dragging");
  });
  window.addEventListener("dragleave", (event) => {
    if (!event.relatedTarget) document.body.classList.remove("dragging");
  });
  window.addEventListener("drop", (event) => {
    event.preventDefault();
    document.body.classList.remove("dragging");
    app.upload([...(event.dataTransfer?.files ?? [])]);
  });

  app.load();
}

if (typeof document !== "undefined") start();
