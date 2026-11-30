(() => {
  "use strict";

  const t = source => window.CodeWizhSite?.text(source) ?? source;
  const format = (pattern, value) => t(pattern).replace("{0}", value);
  const byId = (id) => document.getElementById(id);
  const status = byId("guide-status");
  const release = byId("guide-version");
  const workbench = byId("guide-workbench");
  const fallback = byId("guide-fallback");
  const indexStorage = byId("index-storage");
  const changes = byId("guide-changes");
  const menu = byId("guide-menu");
  const taskSelect = byId("guide-task");
  const panel = byId("guide-panel");
  const cache = new Map();
  const icons = {start: ">_", trace: "ƒ", pr: "Δ", reports: "≡", agents: "◎", reference: "{ }"};
  const reference = {id: "reference", label: "Command reference", title: "Look up a command",
    intro: "Search by command or purpose. Copy a help command to see its arguments for this release."};
  let activeTask = new URLSearchParams(location.search).get("task") || "start";
  let current;
  let revision = 0;

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = t(text);
    if (className) node.className = className;
    return node;
  }

  function enableCopy(button, target, label) {
    button.type = "button";
    button.setAttribute("aria-label", format("Copy {0}", t(label)));
    const initial = button.textContent.trim();
    let timer;
    button.addEventListener("click", async () => {
      clearTimeout(timer);
      let copied = false;
      try {
        await navigator.clipboard.writeText(target.textContent);
        copied = true;
      } catch {
        const selection = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(target);
        selection.removeAllRanges();
        selection.addRange(range);
        try { copied = document.execCommand("copy"); } catch { /* Keep the text selected. */ }
        if (copied) selection.removeAllRanges();
      }
      button.textContent = t(copied ? "Copied" : "Selected");
      status.textContent = copied ? format("Copied {0}.", t(label)) : t("Text selected. Use your device’s Copy command.");
      timer = setTimeout(() => { button.textContent = initial; }, 2000);
    });
  }

  function copyButton(code, label) {
    const button = el("button", "Copy", "copy-action");
    enableCopy(button, code, label);
    return button;
  }

  // Reuse the same accessible copy behaviour for the existing examples.
  const exampleCopy = byId("copy");
  enableCopy(exampleCopy, byId("command"), "the example query");
  exampleCopy.hidden = false;
  for (const pre of document.querySelectorAll("#install pre, #version-history pre")) {
    const code = pre.querySelector("code");
    if (!code) continue;
    const wrapper = el("div", undefined, "install-snippet");
    pre.replaceWith(wrapper);
    wrapper.append(pre, copyButton(code, pre.getAttribute("aria-label") || "the command"));
  }

  function snippet(step) {
    const box = el("div", undefined, "snippet" + (step.kind === "prompt" ? " is-prompt" : ""));
    const pre = el("pre");
    const code = el("code");
    code.textContent = step.kind === "prompt" ? t(step.code) : step.code;
    pre.append(code);
    box.append(pre, copyButton(code, step.kind === "prompt" ? "the agent prompt" : step.title));
    return box;
  }

  function drawReference() {
    const field = el("label", "Search commands", "guide-search");
    const search = el("input");
    search.type = "search";
    search.placeholder = t("e.g. callers, route, tests");
    field.append(search);
    const list = el("ul", undefined, "guide-reference");
    const count = el("p", undefined, "note");
    count.setAttribute("role", "status");
    function filter() {
      const locale = document.documentElement.lang;
      const term = search.value.trim().toLocaleLowerCase(locale);
      const matches = Object.entries(current.commands).filter(([name, description]) =>
        (name + " " + t(description)).toLocaleLowerCase(locale).includes(term));
      list.replaceChildren();
      for (const [name, description] of matches) {
        const item = el("li", undefined, "guide-ref-row");
        const row = el("div", undefined, "ref-top");
        const heading = el("h4"), code = el("code", "codewizh " + name + " --help");
        heading.append(code);
        row.append(heading, copyButton(code, format("{0} help", name)));
        item.append(row, el("p", description));
        list.append(item);
      }
      count.textContent = matches.length ? format(matches.length === 1 ? "{0} command" : "{0} commands", matches.length) : t("No matching commands. Try a different word.");
    }
    search.addEventListener("input", filter);
    panel.append(field, count, list);
    filter();
  }

  function showTask(id, announce = true) {
    const task = [...current.tasks, reference].find((entry) => entry.id === id);
    if (!task) return;
    activeTask = task.id;
    taskSelect.value = task.id;
    for (const button of menu.children) button.setAttribute("aria-pressed", String(button.dataset.task === task.id));
    const title = el("h3", task.title);
    title.id = "guide-task-title";
    panel.replaceChildren(title, el("p", task.intro));
    if (task.id === "reference") {
      drawReference();
    } else {
      const list = el("ol");
      for (const step of task.steps) {
        const row = el("li", undefined, "guide-step");
        row.append(el("h4", step.title), el("p", step.text), snippet(step));
        list.append(row);
      }
      panel.append(list);
    }
    if (announce) status.textContent = current.tag + ". " + t(task.title) + ".";
    window.CodeWizhSite?.updateLinks();
  }

  function drawMenu() {
    menu.replaceChildren();
    taskSelect.replaceChildren();
    for (const task of [...current.tasks, reference]) {
      const button = el("button");
      button.type = "button";
      button.dataset.task = task.id;
      button.setAttribute("aria-controls", "guide-panel");
      const icon = el("span", icons[task.id] || "·", "guide-icon");
      icon.setAttribute("aria-hidden", "true");
      button.append(icon, document.createTextNode(t(task.label)));
      menu.append(button);
      taskSelect.add(new Option(t(task.label), task.id));
    }
  }
  menu.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-task]");
    if (button) showTask(button.dataset.task);
  });
  taskSelect.addEventListener("change", () => showTask(taskSelect.value));

  function showChanges(guide, previous) {
    changes.replaceChildren();
    changes.hidden = true;
    if (!previous) return;
    const added = Object.entries(guide.commands).filter(([name]) => !(name in previous.commands))
      .map(([name, text]) => ["codewizh " + name, text]);
    const flags = Object.entries(guide.options).filter(([name]) => !(name in previous.options));
    const all = [...added, ...flags];
    const details = el("details", undefined, "guide-delta");
    const summary = el("summary", format("What changed in {0}?", guide.tag));
    details.append(summary);
    if (all.length) {
      const list = el("ul");
      for (const [name, text] of all) {
        const row = el("li");
        row.append(el("code", name), document.createTextNode(" — " + t(text)));
        list.append(row);
      }
      details.append(list);
    } else {
      details.append(el("p", format("This release adds no new top-level commands or global options compared with {0}.", previous.tag)));
    }
    changes.append(details);
    changes.hidden = false;
  }

  const catalogShas = new Map();
  for (const row of document.querySelectorAll(".history-table tbody tr")) {
    const tag = row.querySelector(".catalog-version")?.textContent;
    const commit = row.querySelector('.evidence-links a[href*="/tree/"]')?.href.split("/").pop();
    if (tag && /^[0-9a-f]{40}$/.test(commit || "")) catalogShas.set(tag, commit);
  }
  function getGuide(tag) {
    if (!/^v\d+\.\d+\.\d+(?:(?:-rc\.|rc)\d+)?$/.test(tag) || !catalogShas.has(tag)) {
      return Promise.reject(new Error("Unknown release"));
    }
    if (!cache.has(tag)) {
      const request = fetch("./command-guides/" + tag + ".json")
        .then((res) => {
          if (!res.ok) throw new Error("Guide unavailable");
          return res.json();
        }).then((guide) => {
          if (guide.schema !== 1 || guide.tag !== tag || guide.source !== catalogShas.get(tag) ||
              !Array.isArray(guide.tasks) || !guide.tasks.length || !guide.commands || !guide.options) {
            throw new Error("Unexpected guide");
          }
          return guide;
        }).catch((err) => { cache.delete(tag); throw err; });
      cache.set(tag, request);
    }
    return cache.get(tag);
  }

  function indexLocation(guide) {
    const start = guide.tasks.find(task => task.id === "start");
    const location = start?.steps.find(step => step.title === "Locate the index");
    if (location) return location.text;
    // These published guides predate the location step.
    if (guide.tag === "v1.0.0") return "With the default settings, this release stores its SQLite file inside the project’s .codewizh/ directory.";
    if (["v1.0.1", "v2.0.1", "v2.1.1"].includes(guide.tag)) {
      return "This release uses ~/.local/state/codewizh/ by default. An absolute XDG_STATE_HOME changes the location to $XDG_STATE_HOME/codewizh/.";
    }
    return "";
  }

  async function selectVersion() {
    const ticket = ++revision;
    const selected = release.selectedOptions[0];
    if (!selected) return;
    const tag = selected.dataset.tag || selected.value;
    const tags = Array.from(release.options, (option) => option.value).filter((value) => value !== "latest");
    const older = tags.slice(tags.indexOf(tag) + 1).find((value) => tag.includes("rc") || !value.includes("rc"));
    const link = fallback.querySelector("a");
    link.href = "https://github.com/daemonctl/codewizh/blob/" + encodeURIComponent(tag) + "/README.md";
    indexStorage.hidden = true;
    workbench.hidden = true;
    changes.hidden = true;
    fallback.hidden = false;
    try {
      const guide = await getGuide(tag);
      if (ticket !== revision) return;
      current = guide;
      const storage = indexLocation(guide);
      indexStorage.textContent = t(storage);
      indexStorage.hidden = !storage;
      drawMenu();
      showTask(activeTask === "reference" || guide.tasks.some((task) => task.id === activeTask)
        ? activeTask : guide.tasks[0].id);
      fallback.hidden = true;
      workbench.hidden = false;
      if (older) {
        const previous = await getGuide(older).catch(() => null);
        if (ticket === revision) showChanges(guide, previous);
      }
    } catch {
      if (ticket === revision) status.textContent = format("The guide for {0} could not load. The tagged README is available.", tag);
    }
  }
  release.addEventListener("releasechange", selectVersion);
  selectVersion();
})();
