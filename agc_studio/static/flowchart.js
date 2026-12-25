(function () {
  "use strict";

  const NODE_TYPES = ["start", "stage", "decision", "review_gate", "skill_ref", "sub_workflow", "end"];
  const EDGE_KINDS = ["sequence", "branch", "loop_back", "return", "fallback"];
  const EDGE_COLORS = { sequence: "#475569", branch: "#2557d6", loop_back: "#9333ea", return: "#0f766e", fallback: "#c2410c" };
  const csv = (v) => String(v || "").split(",").map((s) => s.trim()).filter(Boolean);
  const optInt = (v) => { const s = String(v === undefined || v === null ? "" : v).trim(); const n = Number(s); return s && Number.isInteger(n) ? n : null; };
  const sList = (v) => (Array.isArray(v) ? v.filter(Boolean) : csv(v));

  function newEmptyDraft() {
    return {
      schema: "agc-workflow-graph/v1", workflow_id: "new-workflow", name: "New Workflow", description: "",
      version: "0.1.0", kind: "workflow", domains: ["general"], work_classes: ["development"],
      authority_mode: "structured_ssot", lossless_editable: true, non_overridable: false,
      required_gates: [], required_harnesses: [], required_tools: [], policy_refs: [],
      nodes: [
        { id: "start", type: "start", role: "execution", label: "Start", ref_id: null, non_overridable: false, max_rounds: null, exit_condition: null, outcome: null, policy_refs: [], required_tools: [], required_harnesses: [], provenance: "explicit" },
        { id: "review", type: "review_gate", role: "execution", label: "Independent Review", ref_id: null, non_overridable: true, max_rounds: 3, exit_condition: "PASS", outcome: null, policy_refs: [], required_tools: [], required_harnesses: [], provenance: "explicit" },
        { id: "done", type: "end", role: "execution", label: "Complete", ref_id: null, non_overridable: false, max_rounds: null, exit_condition: null, outcome: "complete", policy_refs: [], required_tools: [], required_harnesses: [], provenance: "explicit" },
      ],
      edges: [
        { from: "start", to: "review", kind: "sequence", condition: null, label: null, bounded: false, max_rounds: null, exit_condition: null },
        { from: "review", to: "done", kind: "branch", condition: "PASS", label: "PASS", bounded: false, max_rounds: null, exit_condition: null },
        { from: "review", to: "review", kind: "loop_back", condition: "CHANGES_REQUIRED", label: "Rework", bounded: true, max_rounds: 3, exit_condition: "PASS" },
      ],
      undefined_branches: [], parse_warnings: [],
    };
  }

  function cloneDraftFromGraph(g) {
    const src = JSON.parse(JSON.stringify(g));
    src.nodes = (src.nodes || []).filter((n) => n && n.type !== "policy_ref");
    return src;
  }

  function serializeWorkflowDraft(draft) {
    const nodes = (draft.nodes || []).filter((n) => n && n.type !== "policy_ref" && String(n.id || "").trim()).map((n) => ({
      id: String(n.id).trim(),
      type: NODE_TYPES.indexOf(n.type) >= 0 ? n.type : "stage",
      role: n.role === "annotation" || n.type === "skill_ref" || n.type === "sub_workflow" ? "annotation" : "execution",
      label: String(n.label || n.id).trim(),
      ref_id: String(n.ref_id || "").trim() || null,
      max_rounds: optInt(n.max_rounds),
      exit_condition: String(n.exit_condition || "").trim() || null,
      non_overridable: Boolean(n.non_overridable),
      outcome: String(n.outcome || "").trim() || null,
      policy_refs: sList(n.policy_refs), required_tools: sList(n.required_tools), required_harnesses: sList(n.required_harnesses),
      source_ref: n.source_ref || null, provenance: n.provenance || "explicit",
    }));
    const edges = (draft.edges || []).filter((e) => e && String(e.from || "").trim() && String(e.to || "").trim()).map((e) => ({
      from: String(e.from).trim(), to: String(e.to).trim(),
      kind: EDGE_KINDS.indexOf(e.kind) >= 0 ? e.kind : "sequence",
      condition: String(e.condition || "").trim() || null, label: String(e.label || "").trim() || null,
      bounded: Boolean(e.bounded), max_rounds: optInt(e.max_rounds),
      exit_condition: String(e.exit_condition || "").trim() || null, source_ref: e.source_ref || null,
    }));
    return {
      schema: "agc-workflow-graph/v1", workflow_id: String(draft.workflow_id || "").trim(),
      name: String(draft.name || draft.workflow_id || "").trim(), description: String(draft.description || "").trim(),
      version: String(draft.version || "0.1.0").trim(), kind: String(draft.kind || "workflow").trim(),
      domains: sList(draft.domains), work_classes: sList(draft.work_classes),
      authority_mode: "structured_ssot", lossless_editable: true, non_overridable: Boolean(draft.non_overridable),
      required_gates: sList(draft.required_gates), required_harnesses: sList(draft.required_harnesses),
      required_tools: sList(draft.required_tools), policy_refs: sList(draft.policy_refs),
      nodes, edges, undefined_branches: Array.isArray(draft.undefined_branches) ? draft.undefined_branches : [],
      parse_warnings: Array.isArray(draft.parse_warnings) ? draft.parse_warnings : [],
    };
  }

  function computeLayers(execNodes, edges) {
    const ids = new Set(execNodes.map((n) => n.id));
    const adj = {}, indeg = {}, layerOf = {}, visited = new Set();
    execNodes.forEach((n) => { adj[n.id] = []; indeg[n.id] = 0; });
    edges.forEach((e) => { if (e.kind !== "loop_back" && e.from !== e.to && ids.has(e.from) && ids.has(e.to)) { adj[e.from].push(e.to); indeg[e.to] += 1; } });
    const q = execNodes.filter((n) => indeg[n.id] === 0).map((n) => n.id);
    if (!q.length && execNodes.length) q.push(execNodes[0].id);
    q.forEach((id) => { layerOf[id] = 0; visited.add(id); });
    const work = q.slice();
    while (work.length) {
      const cur = work.shift();
      (adj[cur] || []).forEach((nxt) => {
        const nl = (layerOf[cur] || 0) + 1;
        if (layerOf[nxt] === undefined || (nl > layerOf[nxt] && nl < execNodes.length + 2)) layerOf[nxt] = nl;
        if (!visited.has(nxt)) { visited.add(nxt); work.push(nxt); }
      });
    }
    const buckets = {};
    execNodes.forEach((n, i) => { const l = layerOf[n.id] !== undefined ? layerOf[n.id] : i; (buckets[l] = buckets[l] || []).push(n); });
    return Object.keys(buckets).map(Number).sort((a, b) => a - b).map((k) => buckets[k]);
  }

  function formatSourceRef(sr) {
    if (!sr || typeof sr !== "object") return "none";
    const ln = sr.line ? ":" + sr.line + (sr.end_line && sr.end_line !== sr.line ? "-" + sr.end_line : "") : "";
    return (sr.file || "unknown") + ln + (sr.sha256 ? ":" + String(sr.sha256).slice(0, 12) : "");
  }

  function drawNodeShape(svgEl, g, box, node, isSel) {
    const stroke = isSel ? "#0f172a" : node.type === "review_gate" ? (node.non_overridable ? "#b3261e" : "#4338ca") : node.type === "decision" ? "#9a5b00" : node.type === "start" ? "#0f766e" : node.type === "end" ? "#137333" : "#2557d6";
    const fill = node.type === "review_gate" ? (node.non_overridable ? "#fef2f2" : "#eef2ff") : node.type === "decision" ? "#fef3dc" : node.type === "start" ? "#ecfdf5" : node.type === "end" ? "#e6f4ea" : "#ffffff";
    if (node.type === "decision") {
      const m = box.y + box.h / 2;
      g.appendChild(svgEl("polygon", { points: [box.x + 14, box.y, box.x + box.w - 14, box.y, box.x + box.w, m, box.x + box.w - 14, box.y + box.h, box.x + 14, box.y + box.h, box.x, m].join(","), fill, stroke, "stroke-width": isSel ? 2.6 : 1.5 }));
    } else {
      g.appendChild(svgEl("rect", { x: box.x, y: box.y, width: box.w, height: box.h, rx: node.type === "start" || node.type === "end" ? 22 : 8, fill, stroke, "stroke-width": isSel ? 2.6 : 1.5 }));
      if (node.type === "review_gate") g.appendChild(svgEl("rect", { x: box.x + 4, y: box.y + 4, width: box.w - 8, height: box.h - 8, rx: 5, fill: "none", stroke, "stroke-width": 0.9 }));
    }
    const title = svgEl("text", { x: box.x + box.w / 2, y: box.y + (node.type === "review_gate" ? 20 : 28), "text-anchor": "middle" });
    title.textContent = String(node.label || node.id).slice(0, 32);
    g.appendChild(title);
    if (node.type === "review_gate") {
      const badge = svgEl("text", { x: box.x + box.w / 2, y: box.y + 37, "text-anchor": "middle", class: "fc-badge-text", fill: node.non_overridable ? "#b3261e" : "#3730a3" });
      badge.textContent = (node.non_overridable ? "NON-OVERRIDABLE" : "GATE") + (node.max_rounds ? " · max " + node.max_rounds : "");
      g.appendChild(badge);
    }
  }

  function renderStageFlowchartSvg(graph, selectedNodeId, onSelectNode, svgEl) {
    const nodes = graph.nodes || [], edges = graph.edges || [];
    const isAnn = (n) => n.role === "annotation" || n.type === "skill_ref" || n.type === "sub_workflow";
    const execNodes = nodes.filter((n) => !isAnn(n)), annNodes = nodes.filter(isAnn);
    const layers = computeLayers(execNodes, edges);
    const nodeW = 240, nodeH = 48, gapX = 28, gapY = 48, startX = 96, pos = {}, annPos = [], synthEdges = [];
    let maxRowW = nodeW;
    layers.forEach((row, rIdx) => {
      maxRowW = Math.max(maxRowW, row.length * nodeW + (row.length - 1) * gapX);
      row.forEach((n, cIdx) => { pos[n.id] = { x: startX + cIdx * (nodeW + gapX), y: 24 + rIdx * (nodeH + gapY), w: nodeW, h: nodeH }; });
    });
    const annX = startX + maxRowW + 76;
    let annY = 24;
    annNodes.forEach((an) => {
      const oe = edges.find((e) => e.to === an.id && pos[e.from]);
      const y = oe ? Math.max(annY, pos[oe.from].y + 8) : annY;
      pos[an.id] = { x: annX, y, w: 196, h: 32 };
      annPos.push({ node: an, box: pos[an.id] }); annY = y + 40;
    });
    // Visual-only synthetic policy_ref badges derived from node.policy_refs (never stored in graph.nodes)
    execNodes.forEach((n) => (n.policy_refs || []).forEach((pref, idx) => {
      const y = Math.max(annY, pos[n.id].y + 8), box = { x: annX, y, w: 196, h: 28 };
      annPos.push({ node: { id: "__synth_policy__" + n.id + "_" + idx, type: "policy_ref", label: "Policy: " + pref, synthetic: true, ownerId: n.id }, box });
      synthEdges.push({ from: pos[n.id], to: box }); annY = y + 36;
    }));
    const width = Math.max(760, annX + 224), height = Math.max(240, layers.length * (nodeH + gapY) + 48, annY + 24);
    const svg = svgEl("svg", { viewBox: "0 0 " + width + " " + height, width: "100%", height: String(height) });
    const defs = svgEl("defs");
    Object.keys(EDGE_COLORS).forEach((k) => {
      const m = svgEl("marker", { id: "fc-arrow-" + k, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse" });
      m.appendChild(svgEl("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: EDGE_COLORS[k] })); defs.appendChild(m);
    });
    svg.appendChild(defs);
    let loopIdx = 0;
    edges.forEach((e) => {
      const a = pos[e.from], b = pos[e.to];
      if (!a || !b) return;
      const color = EDGE_COLORS[e.kind] || "#475569";
      const lbl = e.kind === "loop_back" ? (e.condition || "loop") + (e.max_rounds ? " (max " + e.max_rounds + ")" : "") + (e.exit_condition ? " -> " + e.exit_condition : "") : (e.condition || e.label || "");
      let d = "", lx = 0, ly = 0, dash = "";
      if (e.kind === "loop_back") {
        const off = 22 + (loopIdx++ % 3) * 18;
        d = "M " + a.x + " " + (a.y + a.h * 0.72) + " C " + (a.x - off - 34) + " " + (a.y + a.h) + ", " + (b.x - off - 34) + " " + b.y + ", " + b.x + " " + (b.y + b.h * 0.28);
        lx = 12; ly = (a.y + b.y + b.h) / 2; dash = "6,3";
      } else if (annNodes.some((an) => an.id === e.to)) {
        d = "M " + (a.x + a.w) + " " + (a.y + a.h / 2) + " L " + b.x + " " + (b.y + b.h / 2); dash = "4,3";
      } else {
        d = "M " + (a.x + a.w / 2) + " " + (a.y + a.h) + " C " + (a.x + a.w / 2) + " " + (a.y + a.h + 24) + ", " + (b.x + b.w / 2) + " " + (b.y - 24) + ", " + (b.x + b.w / 2) + " " + b.y;
        lx = (a.x + b.x + a.w) / 2 + 8; ly = (a.y + a.h + b.y) / 2 + 4;
        if (e.kind === "return" || e.kind === "fallback") dash = "5,3";
      }
      const pAttrs = { d, fill: "none", stroke: color, "stroke-width": e.kind === "loop_back" ? 1.8 : 1.5, "marker-end": "url(#fc-arrow-" + (EDGE_COLORS[e.kind] ? e.kind : "sequence") + ")" };
      if (dash) pAttrs["stroke-dasharray"] = dash;
      svg.appendChild(svgEl("path", pAttrs));
      if (lbl && (e.kind !== "sequence" || e.condition)) {
        const lt = svgEl("text", { x: lx, y: ly, class: "fc-edge-label", fill: color }); lt.textContent = lbl.slice(0, 34); svg.appendChild(lt);
      }
    });
    synthEdges.forEach((se) => svg.appendChild(svgEl("path", { d: "M " + (se.from.x + se.from.w) + " " + (se.from.y + se.from.h / 2) + " L " + se.to.x + " " + (se.to.y + se.to.h / 2), fill: "none", stroke: "#64748b", "stroke-width": 1.1, "stroke-dasharray": "3,3" })));
    execNodes.forEach((n) => {
      const g = svgEl("g", { class: "fc-node" + (selectedNodeId === n.id ? " selected" : ""), "data-node-id": n.id });
      g.addEventListener("click", () => { if (onSelectNode) onSelectNode(n.id); });
      drawNodeShape(svgEl, g, pos[n.id], n, selectedNodeId === n.id); svg.appendChild(g);
    });
    annPos.forEach((en) => {
      const an = en.node, box = en.box;
      const g = svgEl("g", { class: "fc-node" + (selectedNodeId === an.id ? " selected" : ""), "data-node-id": an.id });
      g.addEventListener("click", () => { if (onSelectNode) onSelectNode(an.synthetic ? an.ownerId : an.id); });
      g.appendChild(svgEl("rect", { x: box.x, y: box.y, width: box.w, height: box.h, rx: 6, fill: an.type === "sub_workflow" ? "#f0f9ff" : an.type === "policy_ref" ? "#fefce8" : "#f8fafc", stroke: an.type === "sub_workflow" ? "#0284c7" : an.type === "policy_ref" ? "#ca8a04" : "#64748b", "stroke-width": 1.2, "stroke-dasharray": "4,2" }));
      const t = svgEl("text", { x: box.x + 10, y: box.y + Math.round(box.h / 2 + 4), class: "fc-badge-text", fill: "#334155" });
      t.textContent = String(an.label || an.id).slice(0, 28); g.appendChild(t); svg.appendChild(g);
    });
    return svg;
  }

  function renderValidationPanel(ctx, v) {
    if (!v) return null;
    const el = ctx.el, pill = ctx.pill, errs = v.errors || [], warns = v.warnings || [], sk = v.checks_skipped || [];
    const card = el("div", { className: "card" }, [
      el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
        el("h3", { text: "Live 8-Check Structural Validation" }),
        el("div", { className: "row-wrap" }, [pill(v.status || "UNKNOWN", v.valid ? (sk.length ? "warn" : "ok") : "err"), pill("Checks run: " + (v.checks_run || []).length, "neutral"), sk.length ? pill("Skipped: " + sk.length, "warn") : null]),
      ]),
    ]);
    if (errs.length) card.appendChild(el("ul", { className: "small" }, errs.map((er) => el("li", { text: "[" + er.code + "] " + (er.message || er.detail || JSON.stringify(er)) }))));
    if (warns.length) card.appendChild(el("ul", { className: "small muted" }, warns.map((w) => el("li", { text: typeof w === "string" ? w : JSON.stringify(w) }))));
    if (!errs.length && !warns.length) card.appendChild(el("div", { className: "small muted", text: "0 structural errors, 0 warnings." }));
    return card;
  }

  function renderNodeInspector(ctx, n) {
    const el = ctx.el, card = el("div", { className: "card" }, [el("h3", { text: "Node Inspector" })]);
    if (!n) { card.appendChild(el("p", { className: "small muted", text: "Click any flowchart node to inspect provenance, source_ref, gate bounds, and tool requirements." })); return card; }
    const kv = el("div", { className: "kv-grid" });
    [
      ["id", n.id], ["type", n.type], ["role", n.role || "execution"], ["label", n.label], ["ref_id", n.ref_id || "none"],
      ["provenance", n.provenance || "explicit"], ["source_ref", formatSourceRef(n.source_ref)], ["non_overridable", String(Boolean(n.non_overridable))],
      ["max_rounds", n.max_rounds !== null && n.max_rounds !== undefined ? String(n.max_rounds) : "none"],
      ["exit_condition", n.exit_condition || "none"], ["outcome", n.outcome || "none"],
      ["policy_refs", (n.policy_refs || []).join(", ") || "none"], ["required_harnesses", (n.required_harnesses || []).join(", ") || "none"],
      ["required_tools", (n.required_tools || []).join(", ") || "none"],
    ].forEach((p) => { kv.appendChild(el("div", { className: "kv-key", text: p[0] })); kv.appendChild(el("code", { text: p[1] })); });
    card.appendChild(kv);
    return card;
  }

  function renderStructuredDesigner(ctx, root) {
    const el = ctx.el, ui = ctx.ui, state = ctx.state, fc = state.flowchartData;
    const isRO = Boolean(fc && (fc.authority_mode === "derived_from_markdown" || !fc.lossless_editable));
    root.appendChild(el("div", { className: "card" }, [
      el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
        el("div", null, [el("h3", { text: "Manual Structured Workflow Designer" }), el("div", { className: "small muted", text: "Zero-AI lossless structured_ssot editor. Derived Markdown workflows remain read-only SSOT." })]),
        el("div", { className: "row-wrap" }, [
          ui.bindBtn("New Structured Workflow", "btn btn-sm btn-primary", () => { state.designerOpen = true; state.designerIsNew = true; state.designerDraft = newEmptyDraft(); state.designerBaseSha = null; state.designerValidation = null; state.designerDiff = null; ctx.rerender(); }),
          ui.bindBtn("Edit Selected Workflow", "btn btn-sm", () => { if (!fc || isRO) return; state.designerOpen = true; state.designerIsNew = false; state.designerDraft = cloneDraftFromGraph(fc.flowchart); state.designerBaseSha = fc.flowchart.source_sha256 || null; state.designerValidation = null; state.designerDiff = null; ctx.rerender(); }, !fc || isRO),
        ]),
      ]),
      isRO ? el("div", { className: "helper-warn", text: "Edit disabled: selected workflow is derived_from_markdown (Read-Only SSOT)." }) : null,
    ]));
    if (!state.designerOpen || !state.designerDraft) return;
    const d = state.designerDraft;
    const bindInp = (val, ph, setter, type, w) => { const i = ui.makeInput(val, ph, type); if (w) i.style.width = w; i.addEventListener("input", () => setter(i.value)); return i; };
    const card = el("div", { className: "card stack" }, [
      el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("h3", { text: state.designerIsNew ? "New structured_ssot Workflow" : "Edit structured_ssot: " + d.workflow_id }), ui.bindBtn("Close Editor", "btn btn-sm btn-ghost", () => { state.designerOpen = false; ctx.rerender(); })]),
      el("div", { className: "form-grid" }, [
        ui.field("workflow_id", bindInp(d.workflow_id, "workflow-id", (v) => { d.workflow_id = v; })),
        ui.field("name", bindInp(d.name, "Display name", (v) => { d.name = v; })),
        ui.field("version", bindInp(d.version, "0.1.0", (v) => { d.version = v; })),
        ui.field("domains (CSV)", bindInp((d.domains || []).join(", "), "general", (v) => { d.domains = csv(v); })),
        ui.field("work_classes (CSV)", bindInp((d.work_classes || []).join(", "), "development", (v) => { d.work_classes = csv(v); })),
        ui.field("description", bindInp(d.description, "Description", (v) => { d.description = v; })),
      ]),
      el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("strong", { className: "small", text: "Nodes (" + d.nodes.length + ")" }), ui.bindBtn("+ Add Node", "btn btn-sm", () => { d.nodes.push({ id: "stage_" + (d.nodes.length + 1), type: "stage", role: "execution", label: "Stage", ref_id: null, non_overridable: false, max_rounds: null, exit_condition: null, outcome: null, policy_refs: [], required_tools: [], required_harnesses: [], provenance: "explicit" }); ctx.rerender(); })]),
    ]);
    d.nodes.forEach((n, idx) => {
      const nt = ui.makeSelect(NODE_TYPES, n.type); nt.addEventListener("change", () => { n.type = nt.value; });
      const chk = el("input", { type: "checkbox", checked: Boolean(n.non_overridable) }); chk.addEventListener("change", () => { n.non_overridable = chk.checked; });
      card.appendChild(el("div", { className: "form-row" }, [bindInp(n.id, "id", (v) => { n.id = v; }, "text", "105px"), nt, bindInp(n.label, "label", (v) => { n.label = v; }), bindInp(n.ref_id || "", "ref_id", (v) => { n.ref_id = v; }, "text", "105px"), bindInp(n.max_rounds, "max", (v) => { n.max_rounds = optInt(v); }, "number"), el("label", { className: "inline-check" }, [chk, "non_overridable"]), ui.bindBtn("Remove", "btn btn-sm btn-ghost", () => { d.nodes.splice(idx, 1); ctx.rerender(); })]));
    });
    card.appendChild(el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("strong", { className: "small", text: "Edges (" + d.edges.length + ")" }), ui.bindBtn("+ Add Edge", "btn btn-sm", () => { const fid = d.nodes[0] ? d.nodes[0].id : "start"; d.edges.push({ from: fid, to: fid, kind: "sequence", condition: null, label: null, bounded: false, max_rounds: null, exit_condition: null }); ctx.rerender(); })]));
    d.edges.forEach((e, idx) => {
      const ek = ui.makeSelect(EDGE_KINDS, e.kind); ek.addEventListener("change", () => { e.kind = ek.value; });
      const eb = el("input", { type: "checkbox", checked: Boolean(e.bounded) }); eb.addEventListener("change", () => { e.bounded = eb.checked; });
      card.appendChild(el("div", { className: "form-row" }, [bindInp(e.from, "from", (v) => { e.from = v; }, "text", "95px"), bindInp(e.to, "to", (v) => { e.to = v; }, "text", "95px"), ek, bindInp(e.condition || "", "condition", (v) => { e.condition = v; }, "text", "110px"), bindInp(e.max_rounds, "max", (v) => { e.max_rounds = optInt(v); }, "number"), bindInp(e.exit_condition || "", "exit_condition", (v) => { e.exit_condition = v; }, "text", "110px"), el("label", { className: "inline-check" }, [eb, "bounded"]), ui.bindBtn("Remove", "btn btn-sm btn-ghost", () => { d.edges.splice(idx, 1); ctx.rerender(); })]));
    });
    const savePayload = () => { const p = { graph: serializeWorkflowDraft(d), register_in_catalog: true }; if (!state.designerIsNew && state.designerBaseSha) p.expected_source_sha256 = state.designerBaseSha; return p; };
    card.appendChild(el("div", { className: "row-wrap section-sep" }, [
      ui.bindBtn("Validate (8 Checks)", "btn btn-sm", async () => { try { const r = await ctx.apiPost("/api/workflows/validate", { graph: serializeWorkflowDraft(d), expected_source_sha256: state.designerBaseSha || null }); state.designerValidation = r.validation; ctx.rerender(); } catch (err) { ctx.handleError("Validation failed", err); } }),
      ui.bindBtn("Preview Diff & Compiled SKILL.md", "btn btn-sm", async () => { try { const r = await ctx.apiPost("/api/workflows/render-diff", savePayload()); state.designerDiff = r; state.designerValidation = r.validation; ctx.rerender(); } catch (err) { ctx.handleError("Diff preview failed", err); } }),
      ui.bindBtn("Confirm & Save", "btn btn-sm btn-primary", () => {
        const body = el("div", { className: "stack" }, [el("p", { className: "small", text: "Save structured_ssot workflow '" + d.workflow_id + "' atomically and register in catalog.json?" }), state.designerBaseSha ? el("code", { className: "small", text: "expected_source_sha256: " + state.designerBaseSha }) : null]);
        ctx.openModal("Confirm Workflow Save", body, [
          ui.bindBtn("Cancel", "btn", ctx.closeModal),
          ui.bindBtn("Save Workflow", "btn btn-primary", async () => {
            ctx.closeModal();
            try {
              const saved = await ctx.apiPost("/api/workflows/save", savePayload());
              state.designerBaseSha = saved.source_sha256 || null; state.designerOpen = false;
              ctx.showAlert("ok", "Saved workflow: " + saved.workflow_id, { source_sha256: saved.source_sha256, paths: saved.paths });
              state.workflowsData = await ctx.apiGet("/api/workflows");
              await ctx.selectWorkflow(saved.workflow_id);
            } catch (err) { ctx.handleError("Save blocked", err); }
          }),
        ], true);
      }),
    ]));
    if (state.designerValidation) card.appendChild(renderValidationPanel(ctx, state.designerValidation));
    if (state.designerDiff) {
      const diffs = state.designerDiff.diffs || {}, box = el("div", { className: "section-sep stack" }, [el("strong", { className: "small", text: "Preview Diffs & Compiled SKILL.md" })]);
      Object.keys(diffs).forEach((k) => { if (diffs[k]) box.appendChild(el("div", null, [el("code", { text: k }), el("pre", { className: "diff-pre", text: diffs[k] })])); });
      if (state.designerDiff.rendered_markdown) box.appendChild(el("div", null, [el("code", { text: "Rendered SKILL.md" }), el("pre", { text: state.designerDiff.rendered_markdown })]));
      card.appendChild(box);
    }
    root.appendChild(card);
  }

  function renderFlowchartView(ctx, root) {
    const el = ctx.el, pill = ctx.pill, state = ctx.state, fc = state.flowchartData;
    if (!fc) { root.appendChild(el("div", { className: "card muted small", text: "Select a workflow above to render its Stage Flowchart." })); renderStructuredDesigner(ctx, root); return; }
    const graph = fc.flowchart || { nodes: [], edges: [], undefined_branches: [] };
    const isSSOT = fc.authority_mode === "structured_ssot";
    root.appendChild(el("div", { className: "banner banner-info row-wrap", style: "justify-content:space-between;" }, [
      el("div", { className: "row-wrap" }, [el("strong", { text: fc.workflow_id }), pill(isSSOT ? "structured_ssot (Editable)" : "derived_from_markdown (Read-Only SSOT)", isSSOT ? "ok" : "accent")]),
      el("code", { className: "small", text: "source: " + (graph.source_path || "N/A") + (graph.source_sha256 ? " · sha256:" + String(graph.source_sha256).slice(0, 12) : "") }),
    ]));
    if (fc.stale) root.appendChild(el("div", { className: "banner banner-err small", text: "STALE_GRAPH: Flowchart is out of sync with its on-disk source artifact." }));
    const undef = graph.undefined_branches || [];
    if (undef.length) root.appendChild(el("div", { className: "banner banner-warn small" }, [el("strong", { text: "Undefined Branches (" + undef.length + "):" }), el("ul", { className: "gap-list" }, undef.map((ub) => el("li", { text: typeof ub === "string" ? ub : (ub.condition || ub.reason || ub.description || JSON.stringify(ub)) })))]));
    const selNode = (graph.nodes || []).find((n) => n.id === state.selectedFlowNodeId) || null;
    root.appendChild(el("div", { className: "split-detail" }, [
      el("div", { className: "card" }, [el("h3", { text: "Stage Flowchart (Click any node to inspect)" }), el("div", { className: "svg-wrap" }, [renderStageFlowchartSvg(graph, state.selectedFlowNodeId, (nid) => { state.selectedFlowNodeId = nid; ctx.rerender(); }, ctx.svgEl)])]),
      renderNodeInspector(ctx, selNode),
    ]));
    const vp = renderValidationPanel(ctx, fc.validation);
    if (vp) root.appendChild(vp);
    renderStructuredDesigner(ctx, root);
  }

  window.AGCStudioFlowchart = { serializeWorkflowDraft, renderStageFlowchartSvg, renderFlowchartView, renderStructuredDesigner };
})();
