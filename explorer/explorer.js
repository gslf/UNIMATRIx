"use strict";
/*
 * UNIMATRIx Explorer · the single-page app. Two screens, hash-routed:
 *   #/?recipe=&rev=&show=   the arena: one plain leaderboard per recipe and revision
 *   #/run/<id>?seed=&week=  the run explorer: everything the steward did, week by week (explorer/replay.js)
 * No server, no database, no API: data come only from xCDN files (explorer/data.js).
 */
(function () {
  const D = window.ExplorerData;
  const U = window.ExplorerUI;
  const { h, icon, $ } = U;
  const store = D.store;

  // ================================================================== derived model
  let derived = { version: -1 };
  const byCreatedDesc = (a, b) => String(b.created || "").localeCompare(String(a.created || ""));
  const scoreOf = (e) => e.total;

  /** Recipes with their revisions (newest first), memoised per store version. */
  function model() {
    if (derived.version === store.version) return derived;
    const recipes = new Map();
    for (const e of store.entries) {
      let r = recipes.get(e.recipe);
      if (!r) { r = { id: e.recipe, name: e.recipeName, entries: [] }; recipes.set(e.recipe, r); }
      r.entries.push(e);
    }
    for (const r of recipes.values()) {
      r.entries.sort(byCreatedDesc);
      const revs = new Map();
      for (const e of r.entries) { if (!revs.has(e.revision)) revs.set(e.revision, []); revs.get(e.revision).push(e); }
      r.revisions = [...revs.entries()].map(([rev, list]) => ({ rev, entries: list, latest: list[0].created || "" }))
        .sort((a, b) => String(b.latest).localeCompare(String(a.latest)));
      r.current = r.revisions[0].rev;
      [r.title, r.subtitle] = U.splitName(r.name);
    }
    const priority = id => ({"standard-v4": -2, "hell-v4": -1, "standard-v3.1": 0, "hell-v3.1": 1, "standard-v3": 2, "hell-v3": 3})[id] ?? 4;
    const list = [...recipes.values()].sort((a, b) => priority(a.id) - priority(b.id) || a.name.localeCompare(b.name));
    derived = { version: store.version, recipes: list, byId: recipes };
    return derived;
  }
  // Every complete repeat has equal weight. Only merge identifiable runs.
  function repeatMean(list) {
    const e = list[0];
    if (list.length === 1) return e;
    const sum = xs => xs.reduce((a, b) => a + b, 0);
    const avg = xs => xs.every(U.isNum) ? sum(xs) / xs.length : null;
    const sd = xs => {
      const m = avg(xs);
      return m !== null && xs.length > 1 ? Math.sqrt(sum(xs.map(x => (x - m) ** 2)) / (xs.length - 1)) : null;
    };
    const project = (key, fn) => Object.fromEntries(Object.keys(e[key]).map(k => [k, fn(list.map(r => r[key][k]))]));
    const seedScores = project("seedScores", avg);
    const totals = list.map(r => r.total);
    const aggregate = objs => Object.fromEntries(Object.keys(objs[0]).filter(k => objs.every(o => U.isNum(o?.[k])))
      .map(k => [k, sum(objs.map(o => o[k]))]));
    const collapsed = sum(list.map(r => r.collapsed)), seeds = sum(list.map(r => r.seeds));
    return { ...e, total: avg(totals), relative: avg(list.map(r => r.relative)), wellby: avg(list.map(r => r.wellby)),
      domains: project("domains", avg), workshop: project("workshop", aggregate), usage: aggregate(list.map(r => r.usage)),
      seeds, seedScores, collapsed, collapse: null, fullyCollapsed: collapsed === seeds,
      dispersion: { sd: sd(Object.values(seedScores)), repeatSD: sd(totals) }, repeats: list };
  }
  function boardRows(recipe, rev, show) {
    if (typeof show === "boolean") show = show ? "latest" : "all";
    const groups = new Map();
    for (const e of recipe.entries) {
      if (e.revision !== rev || e.kind !== "model") continue;
      const key = show === "mean" && (!e.engine || !e.candidate || !e.scoringRule || Object.keys(e.seedScores || {}).length !== e.seeds)
        ? e.id : JSON.stringify([e.candidate || [e.model, e.snapshot], e.card?.quantization, e.engine, e.scoringRule, Object.keys(e.seedScores || {}).sort()]);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(e);
    }
    const rows = [...groups.values()].flatMap(list => show === "all" ? list.map((entry, i) => ({ entry, older: i > 0 }))
      : [{ entry: show === "mean" ? repeatMean(list) : list[0], older: false }]);
    rows.sort(({ entry: a }, { entry: b }) => scoreOf(b) - scoreOf(a) || byCreatedDesc(a, b));
    return rows.map((r, i) => ({ ...r, rank: i + 1 }));
  }
  // Test the first two positions using paired seed means. This is a
  // sensitivity check. Repeated weeks within a world are not independent.
  function fragileLead(rows) {
    if (rows.length < 2) return false;
    const [a, b] = rows.slice(0, 2).map(row => row.entry);
    if (!a.engine || a.engine !== b.engine || a.scoringRule !== b.scoringRule) return false;
    const keys = Object.keys(a.seedScores);
    if (keys.length < 2 || keys.length !== Object.keys(b.seedScores).length) return false;
    if (!keys.every(k => U.isNum(a.seedScores[k]) && U.isNum(b.seedScores[k]))) return false;
    const gaps = keys.map(k => a.seedScores[k] - b.seedScores[k]);
    const sum = gaps.reduce((x, y) => x + y, 0);
    return gaps.some(d => sum - d <= 0);
  }
  const runHref = (id, extra) => `#/run/${encodeURIComponent(id)}${extra || ""}`;
  const boardHref = (recipe, rev, show) => {
    const q = new URLSearchParams();
    if (recipe) q.set("recipe", recipe);
    if (rev) q.set("rev", rev);
    if (show && show !== "mean") q.set("show", show);
    const s = q.toString();
    return `#/${s ? "?" + s : ""}`;
  };

  // ================================================================== shell: data panel, files
  function openDataPanel() {
    const dialog = $("data-dialog");
    const body = $("data-body");
    const src = store.source;
    const parts = [];
    if (store.status === "ready") {
      const n = store.entries.length;
      parts.push(h("div", { class: "data-now" }, icon(src.kind === "files" ? "folder" : "server"),
        h("div", null, h("b", null, src.kind === "data" ? "Served data: data/index.xcdn" : "Files opened in this tab"),
          h("span", null, `${n} run${n === 1 ? "" : "s"} · ${model().recipes.length} recipe${model().recipes.length === 1 ? "" : "s"}${store.header && store.header.generated ? ` · index written ${U.dateTime(store.header.generated)}` : ""}`))));
    } else {
      parts.push(h("p", { class: "muted" }, location.protocol === "file:"
        ? "This page was opened straight from disk, where browsers do not let a page read other files: open the data folder (or single .xcdn files) instead."
        : "No data/index.xcdn was found next to this page."));
    }
    parts.push(h("div", { class: "load-grid" },
      U.actionButton("file", "Open .xcdn files", "primary big", () => { dialog.close(); $("file-input").click(); }),
      U.actionButton("folder", "Open a folder", "big", () => { dialog.close(); $("folder-input").click(); })));
    parts.push(h("p", { class: "hint" }, "Pick data/ (index.xcdn and runs/), or one or more run files: a run file alone is enough to explore it. You can also drop files or folders anywhere on the page. Nothing leaves your browser."));
    if (/^https?:$/.test(location.protocol) && store.source.kind === "files") {
      parts.push(U.actionButton("refresh", "Back to the served data/", "", () => { dialog.close(); D.boot(); }));
    }
    if (store.errors.length) {
      parts.push(h("div", { class: "alert warn" }, h("b", null, `${store.errors.length} problem${store.errors.length === 1 ? "" : "s"} while loading`),
        h("ul", { class: "err-list" }, store.errors.slice(0, 12).map((m) => h("li", null, m)))));
    }
    U.fill(body, ...parts);
    if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");
  }

  async function ingest(items) {
    if (!items.length) return;
    const t = U.toast(`Reading ${items.length} file${items.length === 1 ? "" : "s"}…`, "info", { ms: 60000 });
    let result;
    try { result = await D.loadFiles(items); } catch (error) { result = { ok: false, errors: [error.message || String(error)] }; }
    if (t) t.remove();
    if (!result.ok) {
      U.toast(result.errors[0] || "Nothing could be loaded.", "bad", { detail: result.errors.length > 1 ? `${result.errors.length - 1} more problem(s).` : null, ms: 12000 });
      return;
    }
    const extra = result.errors.length ? ` · ${result.errors.length} file${result.errors.length === 1 ? "" : "s"} skipped` : "";
    U.toast(`Opened ${result.loaded} run${result.loaded === 1 ? "" : "s"}${extra}.`, result.errors.length ? "gold" : "good",
      result.errors.length ? { detail: result.errors[0], action: { label: "Details", run: openDataPanel } } : {});
  }
  const filesFromInput = (input) => [...(input.files || [])].map((file) => ({ file, path: file.webkitRelativePath || file.name }));
  async function filesFromDrop(dt) {
    const out = [];
    const items = dt.items ? [...dt.items] : [];
    const entries = items.map((it) => (it.kind === "file" && typeof it.webkitGetAsEntry === "function" ? it.webkitGetAsEntry() : null)).filter(Boolean);
    if (!entries.length) return [...(dt.files || [])].map((file) => ({ file, path: file.name }));
    const walk = async (entry, prefix) => {
      if (entry.isFile) {
        const file = await new Promise((resolve, reject) => entry.file(resolve, reject)).catch(() => null);
        if (file) out.push({ file, path: prefix + file.name });
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        for (;;) {
          const batch = await new Promise((resolve) => reader.readEntries(resolve, () => resolve([])));
          if (!batch.length) break;
          for (const child of batch) await walk(child, `${prefix}${entry.name}/`);
        }
      }
    };
    for (const entry of entries) await walk(entry, "");
    return out;
  }
  function wireFiles() {
    $("load-btn").addEventListener("click", openDataPanel);
    $("data-close").addEventListener("click", () => $("data-dialog").close());
    for (const id of ["file-input", "folder-input"]) {
      const input = $(id);
      input.addEventListener("change", () => { const items = filesFromInput(input); input.value = ""; ingest(items); });
    }
    const overlay = $("drop-overlay");
    let depth = 0;
    const hasFiles = (event) => event.dataTransfer && [...(event.dataTransfer.types || [])].includes("Files");
    window.addEventListener("dragenter", (event) => { if (!hasFiles(event)) return; event.preventDefault(); depth += 1; overlay.hidden = false; });
    window.addEventListener("dragover", (event) => { if (!hasFiles(event)) return; event.preventDefault(); event.dataTransfer.dropEffect = "copy"; });
    window.addEventListener("dragleave", (event) => { if (!hasFiles(event)) return; depth = Math.max(0, depth - 1); if (!depth) overlay.hidden = true; });
    window.addEventListener("drop", async (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      depth = 0;
      overlay.hidden = true;
      ingest(await filesFromDrop(event.dataTransfer));
    });
  }

  // ================================================================== router
  let current = null;
  let lastKey = "";
  function parseHash() {
    const raw = location.hash.replace(/^#\/?/, "");
    const at = raw.indexOf("?");
    const path = at >= 0 ? raw.slice(0, at) : raw;
    const params = new URLSearchParams(at >= 0 ? raw.slice(at + 1) : "");
    const segs = path.split("/").filter(Boolean).map((s) => { try { return decodeURIComponent(s); } catch (e) { return s; } });
    return { segs, params, path };
  }
  function route(force, userNav) {
    if (location.hash && !location.hash.startsWith("#/") && location.hash !== "#") return;
    const key = location.hash || "#/";
    if (!force && key === lastKey && current) return;
    lastKey = key;
    const { segs, params, path } = parseHash();
    const samePath = current && current.path === path;
    if (current && current.destroy) { try { current.destroy(); } catch (e) { console.error(e); } }
    current = null;
    const name = segs[0] || "board";
    let view;
    if (store.status === "idle" || store.status === "loading") view = loadingView();
    else if (store.status === "empty") view = emptyView();
    else if (name === "run") view = window.ExplorerReplay.render({ id: segs[1], params, app: App });
    else view = boardView(params);
    view.path = path;
    current = view;
    U.fill($("view"), view.el);
    document.title = `${view.title ? view.title + " · " : ""}UNIMATRIx Explorer`;
    if (!samePath) {
      window.scrollTo({ top: 0, behavior: "instant" });
      const heading = $("view").querySelector("h1");
      if (heading && userNav) { heading.setAttribute("tabindex", "-1"); heading.focus({ preventScroll: true }); }
    }
  }
  /** Rewrites the address without re-rendering (filters, seed, week). */
  function replaceHash(hash) {
    if (location.hash === hash) return;
    history.replaceState(null, "", hash);
    lastKey = location.hash;
  }
  const go = (hash) => { if (location.hash === hash) route(true, true); else location.hash = hash; };

  // ================================================================== views
  function sectionHead(eyebrow, title, lead, side, level) {
    return h("div", { class: "section-head" + (level === 2 ? " compact" : "") },
      h("div", null, eyebrow ? h("p", { class: "eyebrow" }, eyebrow) : null, h(level === 2 ? "h2" : "h1", null, title), lead ? h("p", { class: "lead" }, lead) : null),
      side || null);
  }
  function backLink(href, label) {
    return h("a", { class: "back-link", href }, icon("back", "sm"), h("span", null, label));
  }
  function notFound(title, text) {
    return h("section", { class: "view" }, sectionHead(null, title), U.emptyNote("alert", title, text, U.linkButton("board", "Leaderboard", "#/", "primary"), U.actionButton("upload", "Open files", "", openDataPanel)));
  }
  function loadingView() {
    return { el: h("section", { class: "view", "aria-busy": "true" },
      h("div", { class: "skeleton", style: { height: "84px", marginBottom: "18px", maxWidth: "640px" }, "aria-hidden": "true" }),
      h("div", { class: "skeleton", style: { height: "420px" }, "aria-hidden": "true" }),
      h("p", { class: "sr-only", role: "status" }, "Loading the Explorer data…")), title: "Loading" };
  }
  function emptyView() {
    const fromDisk = location.protocol === "file:";
    const errs = store.errors.length ? h("div", { class: "alert warn" }, h("b", null, "The data could not be read"), h("ul", { class: "err-list" }, store.errors.map((m) => h("li", null, m)))) : null;
    const el = h("section", { class: "view empty-view" },
      sectionHead("UNIMATRIx · Explorer", "No runs to explore yet",
        fromDisk ? "You opened the Explorer straight from disk. Browsers do not let a page read files on its own: open the data folder or a few .xcdn files below, or serve the folder."
          : store.source.reason === "no-entries" ? "data/index.xcdn exists but lists no runs yet."
            : "No data/index.xcdn was found next to this page. Two ways to fill the Explorer:"),
      errs,
      h("div", { class: "how-grid" },
        h("section", { class: "card how" },
          h("h2", null, h("span", { class: "how-n" }, "1"), "Export runs to data/"),
          h("p", null, "Model runs are exported to explorer/data/ automatically when they finish (unimatrix serve or unimatrix run); older ones with unimatrix export. Then serve the folder:"),
          h("pre", { class: "cmd" }, "python3 -m http.server --directory explorer 8090"),
          /^https?:$/.test(location.protocol) ? U.actionButton("refresh", "Look for data/ again", "", () => D.boot()) : null),
        h("section", { class: "card how" },
          h("h2", null, h("span", { class: "how-n" }, "2"), "Open .xcdn files"),
          h("p", null, "Open data/ (index.xcdn and runs/) or single run files exported by UNIMATRIx. They are read in this tab only."),
          h("div", { class: "load-grid" },
            U.actionButton("file", "Open .xcdn files", "primary big", () => $("file-input").click()),
            U.actionButton("folder", "Open a folder", "big", () => $("folder-input").click())),
          h("p", { class: "hint" }, "Or drop files and folders anywhere on this page."))));
    return { el, title: "No data" };
  }

  function facts(e) {
    const c = e.card;
    const hint = e.model.match(/(?:^|[-_/])(\d+(?:\.\d+)?)b(?=[-_.]|$)/i);
    const size = c.parameters_b ?? (hint ? Number(hint[1]) : null);
    return { size, sizeLabel: size ? size + "B" + (c.parameters_b ? "" : "*") : "",
      arch: String(c.architecture || ""), quant: String(c.quantization || "") };
  }
  function openCard(e) {
    const card = e.card, f = facts(e);
    const values = [["Snapshot", e.snapshot], ["Parameters", f.sizeLabel], ["Active parameters", card.active_parameters_b && card.active_parameters_b + "B"],
      ["Architecture", f.arch], ["Quantization", f.quant],
      ["Context", card.context_tokens ? card.context_tokens + " tokens" : card.context_bytes_verified ? card.context_bytes_verified + " bytes" : null],
      ["Temperature", card.temperature], ["Sampling seed", card.seed], ["Output", card.structured_output],
      ["Max output tokens", card.max_output_tokens], ["Scoring rule", e.scoringRule], ["Seed SD", U.isNum(e.dispersion.sd) ? U.pts(e.dispersion.sd) : null],
      ["Engine", e.engine.slice(0, 12)], ["Decisions", e.usage.calls], ["Truncated", e.usage.truncated],
      ["Parse errors", e.usage.parse_errors], ["Strict calls", e.usage.strict_calls],
      ["Repeat SD", U.isNum(e.dispersion.repeatSD) ? U.pts(e.dispersion.repeatSD) : null]];
    const dialog = h("dialog", { class: "panel-dialog model-detail", "aria-label": "Model card" });
    dialog.append(h("div", { class: "dd-head" }, h("h2", null, e.model),
      h("button", { onclick: () => dialog.close() }, "Close")),
      h("dl", null, values.map(([label, value]) => [h("dt", null, label), h("dd", null, value === 0 ? "0" : String(value || "—"))])),
      h("p", { class: "muted" }, "— Unreported · * Size read from model name"),
      h("div", { class: "load-grid" }, (e.repeats || [e]).map(r =>
        h("a", { href: runHref(r.id), class: "button", onclick: () => dialog.close() },
          U.pts(r.total) + " · " + U.dateTime(r.created) + " →"))));
    document.body.append(dialog);
    dialog.onclose = () => dialog.remove();
    dialog.showModal();
  }
  function comparison(entries, header) {
    const line = (name, value) => h("tr", null, h("th", { scope: "row" }, name),
      entries.map(e => h("td", null, value(e) ?? "—")));
    const auditRatio = (e, key, total = "offered") => {
      const job = e.workshop.D11;
      return job?.[total] ? job[key] + "/" + job[total] : null;
    };
    const seeds = new Set(entries.flatMap(e => Object.keys(e.seedScores || {})));
    const domains = Object.keys(entries[0].domains);
    return h("div", { class: "matrix" }, h("table", null,
      h("thead", null, h("tr", null, h("th", null, "Comparison"), entries.map(e => h("th", null,
        h("a", { href: runHref(e.id) }, e.model), h("small", null, facts(e).quant ? facts(e).quant + " · " : "", e.snapshot, " · ", U.dateShort(e.created)))))),
      h("tbody", null, line("Mean score", e => U.pts(e.total)),
        line("Repeats", e => e.repeats?.length || 1),
        line("Repeat SD", e => U.isNum(e.dispersion.repeatSD) ? U.pts(e.dispersion.repeatSD) : null),
        line("Engine", e => e.engine.slice(0, 10) || null),
        line("Max tokens", e => e.card.max_output_tokens),
        line("Strict calls", e => e.usage.strict_calls),
        line("Truncated", e => e.usage.truncated),
        line("Parse errors", e => e.usage.parse_errors),
        line("Seed SD", e => U.isNum(e.dispersion.sd) ? U.pts(e.dispersion.sd) : null),
        [...seeds].map(s => line("Seed " + s, e => U.isNum(e.seedScores[s]) ? U.pts(e.seedScores[s]) : null)),
        line("Parameters", e => facts(e).sizeLabel || null), line("Architecture", e => facts(e).arch || null),
        line("Quantization", e => facts(e).quant || null),
        domains.includes("D11") ? [
          line("Audit · value", e => auditRatio(e, "value_correct")),
          line("Audit · sources", e => auditRatio(e, "evidence_correct")),
          line("Audit · both at 20+ weeks", e => auditRatio(e, "long_solved", "long_offered"))
        ] : null,
        domains.map(d => line(U.domainName(d, header), e => {
          const job = e.workshop[d];
          const edge = job?.scheduled && job.solved === job.scheduled ? " · ceiling" :
            job?.offered && !job.solved ? " · no passes" : "";
          return U.pts(e.domains[d]) + (job ? " · " + job.solved + "/" + job.offered + " offered · " + job.scheduled + " scheduled" + edge : "");
        })))));
  }
  function method(e) {
    return h("details", { class: "method" }, h("summary", null, "How scoring works"),
      h("div", null,
        h("p", null, h("b", null, "Protocol"), e.weeks ? e.weeks + " weeks × " + (e.seeds / (e.repeats?.length || 1)) + " seeds · up to " + e.actionsPerWeek + " actions per week. " : "",
          "One partial briefing per week. Scripted residents react to the model’s JSON decisions. Compare the same revision and seed set."),
        h("p", null, h("b", null, "Repeats"), "Mean groups matching configurations, engine, rule and seeds. Each run counts once. Run SD measures variation across runs. Seed SD measures variation across seed means. Click a model name for the latest replay or its card for all repeats. Older files without engine data stay separate."),
        h("p", null, h("b", null, "Scoring"), "Exchange rates convert outcomes to points. A collapse stops a seed and deducts 10%. The score averages seed totals. SD is the sample spread across seeds. Domain bars show gross points scaled to 110% of each domain’s maximum."),
        e.workshop?.D11 ? h("p", null, h("b", null, "Matched tests"), "A ceiling means all scheduled tasks passed. Compare equivalent precision settings on identical inputs with panel and compare-panels. Live village states can diverge after a single different decision.") : null,
        e.workshop?.D11 ? h("p", null, h("b", null, "Long context"), "The public archive grows weekly. Settle a permit at a past date using the valid records. Both value and citations must match. Distance counts weeks since the permit. Compare audits reached as well as audits solved.") : null,
        h("p", null, h("b", null, "Workshop"), "Eight society domains plus exact numerical analysis and coding. A program must pass all 32 cases to benefit the village. Open the replay to inspect each test outcome.")));
  }
  let boardQuery = "";
  const selections = new Map();
  let boardSort = { key: "score", descending: true };
  function boardView(params) {
    const m = model();
    if (!m.recipes.length) return emptyView();
    const recipe = m.byId.get(params.get("recipe")) || m.byId.get("standard-v4") || m.byId.get("standard-v3.1") || m.byId.get("standard-v3") || m.byId.get("standard-v2.1") || m.recipes[0];
    const rev = recipe.revisions.some((r) => r.rev === params.get("rev")) ? params.get("rev") : recipe.current;
    const show = ["all", "latest"].includes(params.get("show")) ? params.get("show") : "mean";
    const header = store.header;
    const rows = boardRows(recipe, rev, show);
    const scales = U.domainScales(rows.map((r) => r.entry.domains));
    const models = new Set(recipe.entries.filter((e) => e.revision === rev).map((e) => e.model)).size;
    const refresh = (r, v, s) => { replaceHash(boardHref(r, v, s)); route(true); };

    const controls = h("div", { class: "board-controls" });
    if (m.recipes.length > 1) {
      controls.append(h("fieldset", { class: "ctl" }, h("legend", { class: "label" }, "Recipe"),
        U.segmented("recipe", m.recipes.map((r) => ({ value: r.id, label: r.title, count: r.entries.length })), recipe.id, (v) => refresh(v, null, show), "Recipe")));
    }
    if (recipe.revisions.length > 1) {
      controls.append(h("fieldset", { class: "ctl" }, h("legend", { class: "label" }, "Revision"),
        U.segmented("rev", recipe.revisions.map((r, i) => ({ value: r.rev, label: `${r.rev || "—"}${i === 0 ? " · latest" : ""}`, count: r.entries.length })), rev, (v) => refresh(recipe.id, v, show), "Recipe revision")));
    }
    controls.append(h("fieldset", { class: "ctl" }, h("legend", { class: "label" }, "Runs"),
      U.segmented("show", [{ value: "mean", label: "Mean" }, { value: "latest", label: "Latest" }, { value: "all", label: "All runs" }], show, (v) => refresh(recipe.id, rev, v), "Runs shown")));
    const search = h("input", { type: "search", id: "model-filter", value: boardQuery, placeholder: "Filter by model name", autocomplete: "off", "aria-controls": "leaderboard-table" });
    controls.append(h("label", { class: "board-search" }, h("span", { class: "label" }, "Model name"), search));

    const key = JSON.stringify([recipe.id, rev, show]);
    if (!selections.has(key)) selections.set(key, { ids: new Set(), compare: false });
    const filters = selections.get(key);
    const selected = filters.ids;
    const range = (id, label) => h("input", { type: "number", min: 0, step: "any", placeholder: label, "aria-label": label,
      value: filters[id] || "", oninput: event => { filters[id] = event.target.value; filterRows(); } });
    const choice = (id, title) => {
      const options = [...new Set(rows.map(r => facts(r.entry)[id]))].sort();
      return h("select", { "aria-label": title, onchange: event => { filters[id] = event.target.value; filterRows(); } },
        h("option", { value: "" }, title), options.map(v => h("option", { value: v || "?", selected: filters[id] === (v || "?") }, v || "Unreported")));
    };
    const compareBox = h("div", { class: "comparison", hidden: true });
    const compare = h("button", { class: "small", type: "button", onclick: () => {
      filters.compare = !filters.compare;
      filterRows();
    } });
    const filterToggle = h("button", { class: "small", "aria-expanded": "false", onclick: () => {
      options.hidden = !options.hidden;
      filterToggle.setAttribute("aria-expanded", String(!options.hidden));
    } }, "Filters");
    const options = h("div", { class: "facet-options", hidden: !filters.min && !filters.max && !filters.arch && !filters.quant },
      range("min", "Min B"), range("max", "Max B"), choice("arch", "Architecture"), choice("quant", "Quantization"));
    filterToggle.setAttribute("aria-expanded", String(!options.hidden));
    const fields = h("div", { class: "facets" }, filterToggle, options, compare,
      h("button", { class: "small reset", onclick: () => {
        selected.clear();
        filters.min = filters.max = filters.arch = filters.quant = boardQuery = search.value = "";
        fields.querySelectorAll("input, select").forEach(i => { i.value = ""; });
        filters.compare = false;
        options.hidden = true;
        filterToggle.setAttribute("aria-expanded", "false");
        filterRows();
      } }, "Reset"));
    const sortHeaders = [];
    const sortableHeader = (key, label, className, title) => {
      const direction = h("span", { class: "sort-direction", "aria-hidden": "true" });
      const button = h("button", { type: "button", class: "sort-button", onclick: () => {
        boardSort = { key, descending: boardSort.key === key ? !boardSort.descending : true };
        sortRows();
      } }, label, direction);
      const th = h("th", { scope: "col", class: `${className} sortable`, title }, button);
      sortHeaders.push({ key, th, button, direction });
      return th;
    };
    const table = h("table", { class: "board-table", id: "leaderboard-table" },
      h("caption", { class: "sr-only" }, `Leaderboard of ${recipe.name}, revision ${rev || "unknown"}`),
      h("thead", null, h("tr", null,
        h("th", { scope: "col", class: "c-rank" }, "#"), h("th", { scope: "col", class: "c-who" }, "Steward"), sortableHeader("score", "Score", "c-score"),
        sortableHeader("expert", "× expert", "c-rel", "Score relative to the expert reference on the same seeds"),
        h("th", { scope: "col", class: "c-seeds" }, "Worlds"), h("th", { scope: "col", class: "c-wb", title: "Wellbeing-years above a neutral point of 2" }, "WELLBY"),
        h("th", { scope: "col", class: "c-dom" }, "Domains"), sortableHeader("played", "Played", "c-date"), h("th", { scope: "col", class: "c-go" }, h("span", { class: "sr-only" }, "Open")))));
    const tbody = h("tbody");
    const renderedRows = rows.map((row, i) => {
      const tr = boardRow(row, scales, header, i);
      const e = row.entry;
      const check = h("input", { type: "checkbox", "aria-label": "Compare " + e.model, checked: selected.has(e.id),
        onchange: () => {
          if (check.checked) selected.add(e.id); else selected.delete(e.id);
          filterRows();
        } });
      tr.querySelector(".who").prepend(check);
      return tr;
    });
    function sortRows() {
      const ordered = rows.map((row, i) => ({
        node: renderedRows[i], rank: row.rank,
        value: boardSort.key === "score" ? row.entry.total : boardSort.key === "expert" ? row.entry.relative : Date.parse(row.entry.created),
      }));
      ordered.sort((a, b) => {
        const aValid = Number.isFinite(a.value), bValid = Number.isFinite(b.value);
        if (aValid !== bValid) return aValid ? -1 : 1;
        if (!aValid) return a.rank - b.rank;
        return (boardSort.descending ? b.value - a.value : a.value - b.value) || a.rank - b.rank;
      });
      ordered.forEach(({ node }, i) => { node.style.setProperty("--i", Math.min(i, 14)); tbody.append(node); });
      for (const item of sortHeaders) {
        const active = item.key === boardSort.key;
        if (active) item.th.setAttribute("aria-sort", boardSort.descending ? "descending" : "ascending");
        else item.th.removeAttribute("aria-sort");
        item.direction.textContent = active ? (boardSort.descending ? "↓" : "↑") : "↕";
        item.button.title = active && boardSort.descending ? "Sort ascending" : "Sort descending";
      }
    }
    sortRows();
    table.append(tbody);
    const runCount = U.badge("");
    runCount.setAttribute("role", "status");
    const noMatches = h("p", { class: "empty-note", hidden: true }, "No matches. Reset filters to see all runs.");
    const filterRows = () => {
      const query = search.value.trim().toLowerCase();
      const chosen = rows.map(r => r.entry).filter(e => selected.has(e.id));
      if (!chosen.length) filters.compare = false;
      const count = [filters.min, filters.max, filters.arch, filters.quant].filter(Boolean).length;
      filterToggle.textContent = count ? "Filters · " + count : "Filters";
      compare.disabled = !chosen.length;
      compare.textContent = filters.compare ? "Back to all" : "Compare (" + chosen.length + ")";
      compareBox.hidden = !filters.compare;
      for (const control of [search, ...options.querySelectorAll("input, select"), filterToggle]) control.disabled = filters.compare;
      if (filters.compare) U.fill(compareBox, comparison(chosen, header));
      let visible = 0;
      renderedRows.forEach((row, i) => {
        const e = rows[i].entry, f = facts(e);
        const checked = selected.has(e.id);
        row.querySelector('input[type="checkbox"]').checked = checked;
        row.classList.toggle("picked", checked);
        row.hidden = filters.compare ? !checked : ![e.model, e.snapshot].join(" ").toLowerCase().includes(query)
          || !!filters.min && (!f.size || f.size < Number(filters.min))
          || !!filters.max && (!f.size || f.size > Number(filters.max))
          || !!filters.arch && (f.arch || "?") !== filters.arch
          || !!filters.quant && (f.quant || "?") !== filters.quant;
        if (!row.hidden) visible += 1;
      });
      runCount.textContent = `${visible} row${visible === 1 ? "" : "s"} shown`;
      noMatches.hidden = visible > 0;
    };
    search.addEventListener("input", () => { boardQuery = search.value; filterRows(); });
    filterRows();
    const el = h("section", { class: "view board-view" },
      sectionHead(null, "Leaderboard", "Select runs to compare scores across seeds and domains.", method(rows[0]?.entry || {})),
      controls, fields, compareBox,
      show === "mean" && fragileLead(rows) ? h("p", { class: "alert warn", role: "note" },
        "The top two are sensitive to seed choice. Dropping one seed changes the lead or produces a tie.") : null,
      new Set(rows.map(r => r.entry.engine)).size > 1 ? h("p", { class: "alert warn" }, "Multiple engine versions. Check model cards before comparing scores.") : null,
      h("div", { class: "board-meta" },
        h("span", { class: "bm-title" }, h("b", null, recipe.title), recipe.subtitle ? h("span", null, recipe.subtitle) : null),
        U.badge(`rev ${rev || "—"}`),
        U.badge(`${models} model${models === 1 ? "" : "s"}`),
        runCount),
      rows.length ? h("div", { class: "card board-card" }, table, noMatches) : U.emptyNote("board", "No runs on this revision", "Pick another revision or open more files."));
    return { el, title: "Leaderboard" };
  }
  function boardRow(row, scales, header, i) {
    const e = row.entry;
    const href = runHref(e.id);
    const collapsedTxt = e.collapsed ? `${e.collapsed}/${e.seeds} collapsed` : null;
    const tr = h("tr", { class: "brow" + (e.fullyCollapsed ? " ruined" : "") + (row.older ? " older" : "") + (row.rank === 1 ? " top" : ""), style: { "--i": Math.min(i, 14) } },
      h("td", { class: "c-rank" }, h("span", { class: "rank" }, String(row.rank))),
      h("td", { class: "c-who" },
        h("div", { class: "who" },
          h("div", { class: "who-text" },
            h("a", { href, class: "who-link" }, e.model),
            h("button", { class: "card-link", onclick: () => openCard(e), "aria-label": "Model card for " + e.model },
              [facts(e).sizeLabel, facts(e).arch, facts(e).quant, "Model card ↗"].filter(Boolean).join(" · ")),
            h("small", null, [e.snapshot !== e.model ? e.snapshot : null, row.older ? "older run" : e.repeats ? e.repeats.length + " runs · latest replay ↗" : null].filter(Boolean).join(" · "), h("span", { class: "only-phone" }, `${e.snapshot ? " · " : ""}${U.dateShort(e.created)}`))))),
      h("td", { class: "c-score" },
        h("span", { class: "score" }, U.pts(e.total)),
        e.repeats ? h("small", { class: "sd", title: "Sample standard deviation across run means" }, "Run SD " + U.pts(e.dispersion.repeatSD)) : null,
        U.isNum(e.dispersion.sd) ? h("small", { class: "sd", title: "Sample standard deviation across seeds" }, "Seed SD " + U.pts(e.dispersion.sd)) : null,
        h("small", { class: "only-phone" }, e.fullyCollapsed ? "collapsed" : `${U.times(e.relative)} expert`),
        e.fullyCollapsed ? U.ruinsBadge(e.collapse && U.isNum(e.collapse.week) ? `week ${e.collapse.week}` : "collapsed") : null),
      h("td", { class: "c-rel" }, U.times(e.relative)),
      h("td", { class: "c-seeds" }, String(e.seeds), collapsedTxt && !e.fullyCollapsed ? h("small", { class: "bad-txt" }, collapsedTxt) : null),
      h("td", { class: "c-wb" }, U.isNum(e.wellby) ? U.fixed(e.wellby, 1) : "—"),
      h("td", { class: "c-dom" }, U.equalizer(e.domains, null, scales, header)),
      h("td", { class: "c-date", title: U.dateTime(e.created) }, U.dateShort(e.created)),
      h("td", { class: "c-go" }, icon("chevR")));
    tr.addEventListener("click", (event) => {
      if (event.target.closest("a, button, input")) return;
      if (window.getSelection && String(window.getSelection())) return;
      go(href);
    });
    return tr;
  }

  // ================================================================== boot
  const App = { store, D, U, model, boardRows, fragileLead, runHref, boardHref, go, replaceHash, openCard, openDataPanel, backLink, sectionHead, notFound };
  window.ExplorerApp = App;

  function boot() {
    wireFiles();
    window.addEventListener("hashchange", () => route(false, true));
    let lastStatus = "";
    D.onChange(() => {
      if (store.status === "loading" && lastStatus === "loading") return;
      lastStatus = store.status;
      route(true);
    });
    route(true);
    D.boot();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
