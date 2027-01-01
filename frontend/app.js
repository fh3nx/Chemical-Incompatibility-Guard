"use strict";

const API = "/api/v1";

const CABINET_TYPES = [
  "GENERAL",
  "FLAMMABLE",
  "ACID",
  "OXIDIZING_ACID",
  "BASE",
  "OXIDIZER",
  "WATER_REACTIVE",
  "TOXIC",
];

const DEMO_PRESETS = [
  { label: "Nitric Acid -> Flammable (A1)", chemical: "Nitric Acid", zone: "CAB-A-S1", tone: "block" },
  { label: "Bleach -> Base/Ammonia (C1)", chemical: "Bleach", zone: "CAB-C-S1", tone: "block" },
  { label: "Sulfuric Acid -> Base (C1)", chemical: "Sulfuric Acid", zone: "CAB-C-S1", tone: "block" },
  { label: "Nitric Acid -> Acid/HCl (B1)", chemical: "Nitric Acid", zone: "CAB-B-S1", tone: "block" },
  { label: "Sodium Metal -> General/Water (F1)", chemical: "Sodium Metal", zone: "CAB-F-S1", tone: "block" },
  { label: "Sodium Cyanide -> Acid Room (B1)", chemical: "Sodium Cyanide", zone: "CAB-B-S1", tone: "block" },
  { label: "NaCl -> General/Water (F1)", chemical: "Sodium Chloride", zone: "CAB-F-S1", tone: "allow" },
  { label: "Mystery X -> General (F1)", chemical: "Mystery Reagent X", zone: "CAB-F-S1", tone: "review" },
];

const state = {
  zones: [],
  chemicals: [],
  groups: [],
  groupMap: new Map(),
};

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined) continue;
    if (key === "class") {
      node.className = value;
    } else if (key === "style") {
      Object.assign(node.style, value);
    } else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else {
      node.setAttribute(key, String(value));
    }
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

let toastTimer = null;
function showToast(message, kind = "ok") {
  const banner = document.getElementById("toastBanner");
  banner.textContent = message;
  banner.className = `toast ${kind}`;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => banner.classList.add("hidden"), 4500);
}

async function apiJson(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  const response = await fetch(`${API}${path}`, { ...options, headers });
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  return { ok: response.ok, status: response.status, data };
}

function verdictPill(verdict) {
  return el("span", { class: `status-pill ${String(verdict || "").toLowerCase()}` }, verdict);
}

function groupTag(code) {
  const grp = state.groupMap.get(code);
  const color = grp ? grp.color_hex : "#64748b";
  return el("span", {
    class: "tag",
    style: { borderColor: color, color: "#f8fafc" },
    title: grp ? grp.description : code,
  }, code);
}

function switchTab(tabName) {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
  if (tabName === "rules") loadRules();
  if (tabName === "audit") loadAudit();
  if (tabName === "catalog") renderCatalog();
}

function renderPresets() {
  const host = document.getElementById("presetButtons");
  clear(host);
  for (const preset of DEMO_PRESETS) {
    host.appendChild(
      el(
        "button",
        {
          type: "button",
          class: `preset-btn tone-${preset.tone}`,
          onClick: () => {
            switchTab("guard");
            document.getElementById("chemicalInput").value = preset.chemical;
            syncChemicalSelection(preset.chemical);
            document.getElementById("zoneSelect").value = preset.zone;
            highlightSelectedZone(preset.zone);
            runPlacementCheck();
          },
        },
        preset.label
      )
    );
  }
}

function highlightSelectedZone(zoneCode) {
  document.querySelectorAll(".zone-card").forEach((card) => {
    card.classList.toggle("selected", card.dataset.zoneCode === zoneCode);
  });
}

function renderZones() {
  const select = document.getElementById("zoneSelect");
  const prev = select.value;
  clear(select);
  for (const z of state.zones) {
    select.appendChild(
      el("option", { value: z.code }, `${z.code} — ${z.name} [${z.cabinet_type}] (${z.current_items}/${z.capacity_items})`)
    );
  }
  if (prev && state.zones.some((z) => z.code === prev)) select.value = prev;

  const totalItems = state.zones.reduce((acc, z) => acc + z.current_items, 0);
  document.getElementById("facilitySummary").textContent =
    `${state.zones.length} zones | ${totalItems} stored container(s)`;

  const grid = document.getElementById("zonesGrid");
  clear(grid);
  for (const z of state.zones) {
    const pct = Math.min(100, Math.round((z.current_items / z.capacity_items) * 100));
    grid.appendChild(
      el(
        "article",
        {
          class: `zone-card${select.value === z.code ? " selected" : ""}`,
          "data-zone-code": z.code,
          onClick: (ev) => {
            if (ev.target.closest("button")) return;
            select.value = z.code;
            highlightSelectedZone(z.code);
          },
        },
        el(
          "div",
          { class: "zone-top" },
          el(
            "div",
            {},
            el("div", { class: "zone-code" }, z.code),
            el("div", { class: "zone-name" }, z.name),
            el("div", { class: "muted small" }, `${z.room} • ${z.cabinet} / ${z.shelf}`)
          ),
          el("span", { class: "tag" }, z.cabinet_type)
        ),
        el(
          "div",
          {},
          el("div", { class: "muted small" }, `Capacity: ${z.current_items} / ${z.capacity_items} items`),
          el("div", { class: "capacity-bar" }, el("div", { class: "capacity-fill", style: { width: `${pct}%` } }))
        ),
        z.active_groups.length > 0
          ? el("div", { class: "meta-strip" }, ...z.active_groups.map((g) => groupTag(g)))
          : el("div", { class: "muted small" }, "Empty shelf — no active hazard groups"),
        el(
          "div",
          { class: "zone-items" },
          z.items.length === 0
            ? el("div", { class: "muted small" }, "No containers stored yet.")
            : z.items.map((item) =>
                el(
                  "div",
                  { class: "zone-item-row" },
                  el(
                    "div",
                    {},
                    el("strong", {}, item.chemical.name),
                    el("span", { class: "muted" }, ` (${item.quantity} ${item.unit} • ${item.container_label})`)
                  ),
                  el(
                    "button",
                    {
                      type: "button",
                      class: "btn btn-sm btn-danger-ghost",
                      onClick: () => removeItem(item.id, item.chemical.name, z.code),
                    },
                    "Remove"
                  )
                )
              )
        )
      )
    );
  }
}

function renderCatalog() {
  const chemicalSelect = document.getElementById("chemicalSelect");
  const previousCas = chemicalSelect.value;
  clear(chemicalSelect);
  chemicalSelect.appendChild(el("option", { value: "" }, "Choose a verified catalog chemical..."));
  for (const c of state.chemicals) {
    chemicalSelect.appendChild(
      el(
        "option",
        { value: c.cas_number },
        `${c.name} — ${c.cas_number}${c.formula ? ` — ${c.formula}` : ""}`
      )
    );
  }
  syncChemicalSelection(document.getElementById("chemicalInput").value, previousCas);

  const query = (document.getElementById("catalogSearch").value || "").trim().toLowerCase();
  const tbody = document.getElementById("catalogBody");
  clear(tbody);

  const filtered = state.chemicals.filter((c) => {
    if (!query) return true;
    const blob = [c.name, c.cas_number, c.formula, ...c.aliases].join(" ").toLowerCase();
    return blob.includes(query);
  });

  for (const c of filtered) {
    tbody.appendChild(
      el(
        "tr",
        {},
        el(
          "td",
          {},
          el("strong", {}, c.name),
          c.formula ? el("div", { class: "muted small mono" }, c.formula) : null
        ),
        el("td", { class: "mono" }, c.cas_number),
        el("td", {}, c.phase),
        el(
          "td",
          {},
          c.reactivity_groups.length > 0
            ? el("div", { class: "meta-strip" }, ...c.reactivity_groups.map((g) => groupTag(g)))
            : el("span", { class: "status-pill manual_review" }, "UNCLASSIFIED")
        ),
        el("td", {}, c.required_cabinets.length > 0 ? c.required_cabinets.join(", ") : "Any")
      )
    );
  }
}

function syncChemicalSelection(query, preferredCas = "") {
  const normalizedQuery = query.trim().toLowerCase();
  const matchingChemical =
    state.chemicals.find((chemical) => chemical.cas_number === preferredCas) ||
    state.chemicals.find((chemical) =>
      [
        chemical.name,
        chemical.cas_number,
        chemical.formula,
        ...chemical.aliases,
      ].some((value) => value.trim().toLowerCase() === normalizedQuery)
    );
  document.getElementById("chemicalSelect").value = matchingChemical?.cas_number || "";
}

function renderRegisterCheckboxes() {
  const grpHost = document.getElementById("regGroupsBoxes");
  clear(grpHost);
  for (const g of state.groups) {
    grpHost.appendChild(
      el("label", { class: "checkbox-chip" }, el("input", { type: "checkbox", name: "regGroup", value: g.code }), g.code)
    );
  }

  const cabHost = document.getElementById("regCabinetsBoxes");
  clear(cabHost);
  for (const c of CABINET_TYPES) {
    cabHost.appendChild(
      el("label", { class: "checkbox-chip" }, el("input", { type: "checkbox", name: "regCabinet", value: c }), c)
    );
  }
}

function renderVerificationResult(data, elapsedMs, wasStoreAttempt = false, stored = false) {
  const container = document.getElementById("resultContainer");
  clear(container);
  container.className = "";

  document.getElementById("latencyBadge").textContent =
    `${elapsedMs.toFixed(1)} ms • ${data.checks_performed} rule check(s) • rules v${data.rule_version}`;

  const headlines = {
    ALLOW: stored ? "STORED SAFELY" : "SAFE TO STORE",
    CAUTION: stored ? "STORED WITH CAUTION" : "CAUTION — CONTROLS REQUIRED",
    BLOCK: "CONFLICT DETECTED — BLOCKED",
    MANUAL_REVIEW: "MANUAL REVIEW REQUIRED (FAIL-CLOSED)",
  };

  container.appendChild(
    el(
      "div",
      { class: `verdict-banner ${data.verdict}` },
      el(
        "div",
        {},
        el("div", { class: "verdict-title" }, headlines[data.verdict] || data.verdict),
        el(
          "div",
          { class: "small muted" },
          `Target: ${data.zone_code} (${data.zone_name})` +
            (stored && data.container_label ? ` • Stored as ${data.container_label}` : "")
        )
      ),
      verdictPill(data.verdict)
    )
  );

  const res = data.resolution;
  if (res.matched && res.chemical) {
    const c = res.chemical;
    container.appendChild(
      el(
        "div",
        {},
        el(
          "div",
          { class: "small" },
          el("strong", {}, `${c.name} `),
          el("span", { class: "mono muted" }, `${c.formula ? c.formula + " • " : ""}CAS ${c.cas_number}`),
          el("span", { class: "muted" }, ` • resolved via ${res.matched_by}`)
        ),
        el(
          "div",
          { class: "meta-strip" },
          ...(c.reactivity_groups.length > 0
            ? c.reactivity_groups.map((g) => groupTag(g))
            : [el("span", { class: "status-pill manual_review" }, "NO REACTIVITY GROUPS")]),
          c.required_cabinets.length > 0
            ? el("span", { class: "tag" }, `Requires: ${c.required_cabinets.join(" / ")}`)
            : null
        )
      )
    );
  } else {
    container.appendChild(
      el(
        "div",
        { class: "small muted" },
        `Query "${res.query}" was NOT matched automatically.` +
          (res.suggestions.length > 0 ? ` Suggestions: ${res.suggestions.join(", ")}` : "")
      )
    );
  }

  for (const ex of data.exemptions_applied || []) {
    container.appendChild(el("div", { class: "exemption-note" }, ex));
  }

  if (data.findings.length > 0) {
    container.appendChild(el("h3", {}, `Findings (${data.findings.length})`));
    for (const f of data.findings) {
      container.appendChild(
        el(
          "div",
          { class: `finding-card ${f.severity}` },
          el(
            "div",
            { class: "finding-top" },
            el("div", { class: "finding-title" }, f.hazard_summary),
            el(
              "div",
              {},
              el("span", { class: "tag mono" }, `${f.rule_id} • ${f.rule_kind}`),
              " ",
              el("span", { class: "tag" }, f.scope)
            )
          ),
          el("div", { class: "small" }, f.reaction_detail),
          el(
            "div",
            { class: "finding-meta" },
            `Trigger: ${f.trigger_a} vs ${f.trigger_b}` +
              (f.existing_chemicals.length > 0 ? ` • Existing: ${f.existing_chemicals.join(", ")}` : "")
          ),
          el("div", { class: "finding-meta" }, `Mitigation: ${f.mitigation}`),
          el("div", { class: "finding-meta" }, `Source: ${f.citation}`)
        )
      );
    }
  } else {
    container.appendChild(
      el("div", { class: "exemption-note" }, "No incompatibility, cabinet-class, phase, or capacity conflicts detected for this zone.")
    );
  }

  if (data.recommendations && data.recommendations.length > 0) {
    container.appendChild(el("h3", { style: { marginTop: "0.9rem" } }, "Recommended Safe Alternative Zones"));
    const list = el("div", { class: "rec-list" });
    for (const rec of data.recommendations) {
      list.appendChild(
        el(
          "div",
          { class: "rec-item" },
          el(
            "div",
            {},
            el("strong", { class: "mono" }, rec.zone_code),
            " ",
            el("span", {}, rec.zone_name),
            el("div", { class: "muted small" }, `Score ${rec.score} • ${rec.reasons.join(" • ")}`)
          ),
          el(
            "div",
            { class: "button-row" },
            verdictPill(rec.verdict),
            el(
              "button",
              {
                type: "button",
                class: "btn btn-sm btn-accent",
                onClick: () => {
                  document.getElementById("zoneSelect").value = rec.zone_code;
                  highlightSelectedZone(rec.zone_code);
                  storeChemical(rec.zone_code);
                },
              },
              "Store Here Safely"
            )
          )
        )
      );
    }
    container.appendChild(list);
  } else if (wasStoreAttempt && data.verdict === "BLOCK") {
    container.appendChild(
      el("div", { class: "muted small", style: { marginTop: "0.75rem" } }, "No safe alternative zone with free capacity currently exists.")
    );
  }
}

async function runPlacementCheck() {
  const chemicalQuery = document.getElementById("chemicalInput").value.trim();
  const zoneCode = document.getElementById("zoneSelect").value;
  if (!chemicalQuery || !zoneCode) return;

  const t0 = performance.now();
  const res = await apiJson("/placements/check", {
    method: "POST",
    body: JSON.stringify({ chemical_query: chemicalQuery, zone_code: zoneCode, actor: "demo-presenter" }),
  });
  const elapsed = performance.now() - t0;

  if (!res.ok) {
    showToast(res.data?.detail || "Placement check failed", "err");
    return;
  }
  renderVerificationResult(res.data, elapsed, false, false);
}

async function storeChemical(overrideZoneCode = null) {
  const chemicalQuery = document.getElementById("chemicalInput").value.trim();
  const zoneCode = overrideZoneCode || document.getElementById("zoneSelect").value;
  const label = document.getElementById("labelInput").value.trim();
  const quantity = Number(document.getElementById("qtyInput").value || 1.0);
  const unit = document.getElementById("unitSelect").value;
  const acknowledgeCaution = document.getElementById("cautionAck").checked;

  if (!chemicalQuery || !zoneCode) {
    showToast("Enter a chemical and target zone first.", "err");
    return;
  }

  const t0 = performance.now();
  const res = await apiJson("/placements/store", {
    method: "POST",
    body: JSON.stringify({
      chemical_query: chemicalQuery,
      zone_code: zoneCode,
      container_label: label,
      quantity,
      unit,
      acknowledge_caution: acknowledgeCaution,
      actor: "demo-presenter",
    }),
  });
  const elapsed = performance.now() - t0;

  if (res.status === 201) {
    renderVerificationResult(res.data, elapsed, true, true);
    showToast(`Stored ${res.data.resolution.chemical.name} safely in ${zoneCode}.`, "ok");
    await refreshCoreData();
    await runFacilityScan(true);
  } else if (res.status === 409) {
    renderVerificationResult(res.data, elapsed, true, false);
    showToast(`Store BLOCKED in ${zoneCode} (${res.data.verdict}). Choose a recommended safe zone.`, "err");
  } else {
    showToast(res.data?.detail || "Store failed", "err");
  }
}

async function removeItem(itemId, chemName, zoneCode) {
  const res = await apiJson(`/placements/items/${itemId}?actor=demo-presenter`, { method: "DELETE" });
  if (!res.ok) {
    showToast(res.data?.detail || "Could not remove container.", "err");
    return;
  }
  showToast(`Removed ${chemName} from ${zoneCode}.`, "ok");
  await refreshCoreData();
  await runFacilityScan(true);
}

async function runFacilityScan(silent = false) {
  const res = await apiJson("/placements/audit-scan");
  if (!res.ok) return;
  const badge = document.getElementById("healthBadge");
  document.getElementById("ruleVersionBadge").textContent = `Rules v${res.data.rule_version}`;
  const panel = document.getElementById("scanIssuesPanel");
  clear(panel);

  if (res.data.conflict_count === 0) {
    badge.className = "status-pill allow";
    badge.textContent = `Facility: 0 Conflicts (${res.data.items_scanned} items)`;
    panel.classList.add("hidden");
    if (!silent) showToast(`Scan clean: ${res.data.items_scanned} item(s) across ${res.data.zones_scanned} zones — 0 conflicts.`, "ok");
  } else {
    badge.className = "status-pill block";
    badge.textContent = `Facility: ${res.data.conflict_count} Conflict(s)`;
    panel.classList.remove("hidden");
    panel.appendChild(el("strong", {}, `Retroactive Scan Found ${res.data.conflict_count} Existing Issue(s):`));
    for (const issue of res.data.issues) {
      panel.appendChild(
        el(
          "div",
          { class: "small", style: { marginTop: "0.3rem" } },
          `${issue.zone_code}: ${issue.chemical_name} (${issue.container_label}) — ${issue.verdict}: ${issue.findings.map((f) => f.hazard_summary).join("; ")}`
        )
      );
    }
    if (!silent) showToast(`Scan found ${res.data.conflict_count} conflict(s)!`, "err");
  }
}

async function loadRules() {
  const [groupRulesRes, overridesRes] = await Promise.all([
    apiJson("/rules/groups"),
    apiJson("/rules/overrides"),
  ]);

  const groupsHost = document.getElementById("groupsGrid");
  clear(groupsHost);
  for (const g of state.groups) {
    groupsHost.appendChild(
      el(
        "div",
        { class: "group-card", style: { borderTopColor: g.color_hex } },
        el("div", { class: "group-card-code", style: { color: g.color_hex } }, g.code),
        el("strong", {}, g.name),
        el("div", { class: "muted small" }, g.description)
      )
    );
  }

  if (groupRulesRes.ok) {
    const body = document.getElementById("groupRulesBody");
    clear(body);
    for (const r of groupRulesRes.data) {
      body.appendChild(
        el(
          "tr",
          {},
          el("td", { class: "mono" }, `GR-${String(r.id).padStart(3, "0")}`),
          el("td", {}, groupTag(r.group_a), " + ", groupTag(r.group_b)),
          el("td", {}, verdictPill(r.severity)),
          el("td", { class: "mono small" }, r.scope),
          el("td", {}, r.hazard_summary),
          el("td", { class: "muted small" }, r.mitigation),
          el("td", { class: "muted small" }, r.citation)
        )
      );
    }
  }

  if (overridesRes.ok) {
    const body = document.getElementById("overridesBody");
    clear(body);
    for (const o of overridesRes.data) {
      body.appendChild(
        el(
          "tr",
          {},
          el("td", { class: "mono" }, `CO-${String(o.id).padStart(3, "0")}`),
          el("td", {}, el("strong", {}, `${o.chemical_a_name || o.cas_a} (${o.cas_a})`), " + ", el("strong", {}, `${o.chemical_b_name || o.cas_b} (${o.cas_b})`)),
          el("td", {}, verdictPill(o.severity)),
          el("td", { class: "mono small" }, o.scope),
          el("td", {}, el("strong", {}, o.hazard_summary), el("div", { class: "muted small" }, o.reaction_detail)),
          el("td", { class: "muted small" }, o.citation)
        )
      );
    }
  }
}

async function loadAudit() {
  const res = await apiJson("/audit?limit=100");
  if (!res.ok) return;
  const body = document.getElementById("auditBody");
  clear(body);
  for (const row of res.data) {
    const timeStr = new Date(row.created_at).toISOString().replace("T", " ").slice(0, 19);
    body.appendChild(
      el(
        "tr",
        {},
        el("td", { class: "mono small" }, timeStr),
        el("td", { class: "mono small" }, row.action),
        el("td", {}, row.chemical_input),
        el("td", { class: "mono small" }, row.resolved_cas || "-"),
        el("td", { class: "mono small" }, row.target_zone_code || "-"),
        el("td", {}, verdictPill(row.verdict)),
        el("td", { class: "small" }, row.summary),
        el("td", { class: "mono small muted" }, `v${row.rule_version}`)
      )
    );
  }
}

async function testCasCheckDigit() {
  const raw = document.getElementById("casTestInput").value.trim();
  const box = document.getElementById("casTestResult");
  if (!raw) return;
  const res = await apiJson(`/chemicals/validate-cas/${encodeURIComponent(raw)}`);
  if (!res.ok) return;
  box.className = `cas-result ${res.data.valid ? "valid" : "invalid"}`;
  box.textContent = res.data.valid
    ? `VALID CAS ${res.data.normalized_cas}: ${res.data.explanation}`
    : `INVALID: ${res.data.error}`;
}

async function registerChemical(ev) {
  ev.preventDefault();
  const groups = Array.from(document.querySelectorAll('input[name="regGroup"]:checked')).map((i) => i.value);
  const cabinets = Array.from(document.querySelectorAll('input[name="regCabinet"]:checked')).map((i) => i.value);
  const aliases = document.getElementById("regAliases").value.split(",").map((s) => s.trim()).filter(Boolean);

  const res = await apiJson("/chemicals", {
    method: "POST",
    body: JSON.stringify({
      cas_number: document.getElementById("regCas").value.trim(),
      name: document.getElementById("regName").value.trim(),
      formula: document.getElementById("regFormula").value.trim(),
      phase: document.getElementById("regPhase").value,
      reactivity_groups: groups,
      required_cabinets: cabinets,
      aliases,
    }),
  });
  if (!res.ok) {
    showToast(res.data?.detail || "Registration rejected.", "err");
    return;
  }
  showToast(`Registered ${res.data.name} (${res.data.cas_number}).`, "ok");
  document.getElementById("registerChemForm").reset();
  await refreshCoreData();
}

async function resetDemo() {
  const res = await apiJson("/demo/reset", { method: "POST" });
  if (!res.ok) {
    showToast(res.data?.detail || "Reset failed.", "err");
    return;
  }
  const container = document.getElementById("resultContainer");
  container.className = "result-empty";
  container.textContent = "Demo reset complete. Pick a preset or enter a chemical.";
  await refreshCoreData();
  await runFacilityScan(true);
  await loadAudit();
  showToast("Clean class-demo baseline restored.", "ok");
}

async function refreshCoreData() {
  const [groupsRes, chemsRes, zonesRes] = await Promise.all([
    apiJson("/groups"),
    apiJson("/chemicals"),
    apiJson("/zones"),
  ]);
  if (groupsRes.ok) {
    state.groups = groupsRes.data;
    state.groupMap = new Map(state.groups.map((g) => [g.code, g]));
  }
  if (chemsRes.ok) state.chemicals = chemsRes.data;
  if (zonesRes.ok) state.zones = zonesRes.data;

  renderZones();
  renderCatalog();
  if (!document.getElementById("regGroupsBoxes").hasChildNodes()) {
    renderRegisterCheckboxes();
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  renderPresets();
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  document.getElementById("placementForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    runPlacementCheck();
  });
  document.getElementById("chemicalSelect").addEventListener("change", (ev) => {
    const chemical = state.chemicals.find((item) => item.cas_number === ev.target.value);
    if (chemical) document.getElementById("chemicalInput").value = chemical.name;
  });
  document.getElementById("chemicalInput").addEventListener("input", () => {
    document.getElementById("chemicalSelect").value = "";
  });
  document.getElementById("storeBtn").addEventListener("click", () => storeChemical());
  document.getElementById("zoneSelect").addEventListener("change", (ev) => highlightSelectedZone(ev.target.value));
  document.getElementById("casTestBtn").addEventListener("click", testCasCheckDigit);
  document.getElementById("scanBtn").addEventListener("click", () => runFacilityScan(false));
  document.getElementById("resetBtn").addEventListener("click", resetDemo);
  document.getElementById("refreshAuditBtn").addEventListener("click", loadAudit);
  document.getElementById("catalogSearch").addEventListener("input", renderCatalog);
  document.getElementById("registerChemForm").addEventListener("submit", registerChemical);

  await refreshCoreData();
  await runFacilityScan(true);
});
