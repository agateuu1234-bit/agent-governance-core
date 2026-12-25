(function () {
  "use strict";

  const ALL_AGENTS = ["antigravity", "omp", "codex", "claude"];
  const csv = (v) => String(v || "").split(",").map((s) => s.trim()).filter(Boolean);
  const lines = (v) => String(v || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const sList = (v) => (Array.isArray(v) ? v.filter(Boolean) : csv(v));
  const backupKey = (agent, scope, projectDir) => agent + "::" + scope + "::" + (scope === "project" ? String(projectDir || "").trim() : "");

  function newProfileDraft(pd) {
    if (pd && pd.profile) return JSON.parse(JSON.stringify(pd.profile));
    return {
      schema: "agc-profile/v1", profile_id: "default-profile", mode: "workflow", fail_closed: true,
      classification: { field: "", allowed_values: [] },
      routes: [{ id: "default", when: { default: true }, workflows: (pd && pd.catalog_workflows || []).slice(0, 1), required_skills: [], optional_skills: [] }],
      policy_docs: [],
    };
  }

  function serializeProfileDraft(draft) {
    const out = { schema: "agc-profile/v1", profile_id: String(draft.profile_id || "").trim(), mode: draft.mode === "skills_only" ? "skills_only" : "workflow", fail_closed: true };
    const cls = draft.classification || {}, cf = String(cls.field || "").trim(), cv = sList(cls.allowed_values);
    if (cf && cv.length) out.classification = { field: cf, allowed_values: cv };
    const routes = (draft.routes || []).map((r) => {
      const w = r.when || {}, when = {}, ci = sList(w.class_in), di = sList(w.domain_in).map((x) => x.toLowerCase());
      if (ci.length) when.class_in = ci;
      if (di.length) when.domain_in = di;
      if (w.default || (!ci.length && !di.length)) when.default = true;
      const item = { when, workflows: sList(r.workflows), required_skills: sList(r.required_skills), optional_skills: sList(r.optional_skills) };
      if (String(r.id || "").trim()) item.id = String(r.id).trim();
      return item;
    });
    if (out.mode === "workflow" || routes.length) out.routes = routes;
    const docs = (draft.policy_docs || []).filter((d) => String(d.id || "").trim() || String(d.rel_path || "").trim()).map((d) => ({
      id: String(d.id || "").trim(), label: String(d.label || d.id || "").trim(),
      source_root: String(d.source_root || "library").trim(), rel_path: String(d.rel_path || "").trim(), required: d.required !== false,
    }));
    if (docs.length) out.policy_docs = docs;
    return out;
  }

  function renderProfileDesigner(ctx, root) {
    const el = ctx.el, ui = ctx.ui, pill = ctx.pill, state = ctx.state, pd = state.profileData;
    if (!state.profileDraft) state.profileDraft = newProfileDraft(pd);
    const d = state.profileDraft;
    if (!d.classification) d.classification = { field: "", allowed_values: [] };
    if (!Array.isArray(d.routes)) d.routes = [];
    if (!Array.isArray(d.policy_docs)) d.policy_docs = [];
    const bindInp = (val, ph, setter, w) => { const i = ui.makeInput(val, ph); if (w) i.style.width = w; i.addEventListener("input", () => { setter(i.value); invalidate(); }); return i; };
    const invalidate = () => { state.profilePreview = null; state.profilePreviewKey = null; state.profilePreviewDraft = null; state.profileStripAck = false; };
    const curProfKey = () => JSON.stringify(serializeProfileDraft(d));

    root.appendChild(el("div", { className: "banner banner-info small stack" }, [
      el("div", null, [el("strong", { text: "Declarative Profile Semantics: " }), (pd && pd.route_semantics_note) || "routes[].workflows is a matched resource set, NOT an ordered DAG."]),
      el("div", { text: (pd && pd.separation_note) || "Catalog registration and Profile binding remain separate steps; Markdown prose is never copied." }),
    ]));
    const modeSel = ui.makeSelect(["workflow", "skills_only"], d.mode); modeSel.addEventListener("change", () => { d.mode = modeSel.value; invalidate(); ctx.rerender(); });
    const card = el("div", { className: "card stack" }, [
      el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("h2", { text: "Visual Profile Designer (agc-profile/v1)" }), pill(pd && pd.exists ? "sha256:" + String(pd.sha256 || "").slice(0, 12) : "New profile draft", "accent")]),
      el("div", { className: "form-grid" }, [
        ui.field("profile_id", bindInp(d.profile_id, "profile-id", (v) => { d.profile_id = v; })),
        ui.field("mode", modeSel),
        ui.field("classification.field (optional)", bindInp(d.classification.field || "", "work_class", (v) => { d.classification.field = v; })),
        ui.field("allowed_values (CSV)", bindInp((d.classification.allowed_values || []).join(", "), "development, non-development", (v) => { d.classification.allowed_values = csv(v); })),
      ]),
      pd ? el("div", { className: "small muted", text: "Catalog workflows: " + ((pd.catalog_workflows || []).join(", ") || "none") + " · Catalog skills: " + ((pd.catalog_skills || []).join(", ") || "none") }) : null,
      el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("strong", { className: "small", text: "Routes (" + d.routes.length + ")" }), ui.bindBtn("+ Add Route", "btn btn-sm", () => { d.routes.push({ id: "route-" + (d.routes.length + 1), when: { default: false, class_in: [], domain_in: [] }, workflows: [], required_skills: [], optional_skills: [] }); invalidate(); ctx.rerender(); })]),
    ]);
    d.routes.forEach((r, idx) => {
      if (!r.when) r.when = {};
      const chk = el("input", { type: "checkbox", checked: Boolean(r.when.default) }); chk.addEventListener("change", () => { r.when.default = chk.checked; invalidate(); });
      card.appendChild(el("div", { className: "form-row" }, [
        bindInp(r.id || "", "route-id", (v) => { r.id = v; }, "105px"), el("label", { className: "inline-check" }, [chk, "default"]),
        bindInp((r.when.class_in || []).join(", "), "class_in CSV", (v) => { r.when.class_in = csv(v); }, "125px"),
        bindInp((r.when.domain_in || []).join(", "), "domain_in CSV", (v) => { r.when.domain_in = csv(v); }, "125px"),
        bindInp((r.workflows || []).join(", "), "workflows CSV", (v) => { r.workflows = csv(v); }),
        bindInp((r.required_skills || []).join(", "), "required_skills CSV", (v) => { r.required_skills = csv(v); }),
        bindInp((r.optional_skills || []).join(", "), "optional_skills CSV", (v) => { r.optional_skills = csv(v); }),
        ui.bindBtn("Remove", "btn btn-sm btn-ghost", () => { d.routes.splice(idx, 1); invalidate(); ctx.rerender(); }),
      ]));
    });
    card.appendChild(el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("strong", { className: "small", text: "Policy Docs (" + d.policy_docs.length + ")" }), ui.bindBtn("+ Add Policy Doc", "btn btn-sm", () => { d.policy_docs.push({ id: "doc-" + (d.policy_docs.length + 1), label: "Policy Doc", source_root: "library", rel_path: "", required: true }); invalidate(); ctx.rerender(); })]));
    d.policy_docs.forEach((doc, idx) => {
      const rq = el("input", { type: "checkbox", checked: doc.required !== false }); rq.addEventListener("change", () => { doc.required = rq.checked; invalidate(); });
      card.appendChild(el("div", { className: "form-row" }, [bindInp(doc.id, "id", (v) => { doc.id = v; }, "105px"), bindInp(doc.label, "label", (v) => { doc.label = v; }, "135px"), bindInp(doc.source_root || "library", "source_root", (v) => { doc.source_root = v; }, "95px"), bindInp(doc.rel_path, "rel_path", (v) => { doc.rel_path = v; }), el("label", { className: "inline-check" }, [rq, "required"]), ui.bindBtn("Remove", "btn btn-sm btn-ghost", () => { d.policy_docs.splice(idx, 1); invalidate(); ctx.rerender(); })]));
    });

    const prev = state.profilePreview, keyMatches = Boolean(prev && state.profilePreviewKey === curProfKey());
    const needsStrip = Boolean(prev && prev.requires_strip_confirmation);
    const canApply = Boolean(prev && keyMatches && prev.can_apply && (!needsStrip || state.profileStripAck));
    card.appendChild(el("div", { className: "row-wrap section-sep" }, [
      ui.bindBtn("Preview Diff", "btn btn-sm btn-primary", async () => {
        try {
          const snap = serializeProfileDraft(d);
          state.profileStripAck = false;
          state.profilePreview = await ctx.apiPost("/api/profile/preview", { profile: snap });
          state.profilePreviewKey = JSON.stringify(snap);
          state.profilePreviewDraft = snap;
          ctx.rerender();
        } catch (err) { ctx.handleError("Profile preview failed", err); }
      }),
      ui.bindBtn("Confirm & Apply", "btn btn-sm btn-danger", async () => {
        if (!state.profilePreview || state.profilePreviewKey !== curProfKey()) { ctx.handleError("Profile changed since preview", { reason: "PREVIEW_STALE" }); ctx.rerender(); return; }
        try {
          const out = await ctx.apiPost("/api/profile/apply", { profile: state.profilePreviewDraft, expected_before_sha256: prev ? prev.before_sha256 : null, confirm_strip_warnings: Boolean(state.profileStripAck) });
          ctx.showAlert("ok", "Profile applied", { after_sha256: out.after_sha256, backup_id: out.backup_id });
          invalidate();
          state.profileData = await ctx.apiGet("/api/profile"); state.profileDraft = newProfileDraft(state.profileData);
          state.governanceData = await ctx.apiGet("/api/governance"); ctx.rerender();
        } catch (err) { ctx.handleError("Profile apply blocked", err); }
      }, !canApply),
    ]));
    root.appendChild(card);
    if (prev) {
      const pCard = el("div", { className: "card stack" }, [el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("h3", { text: "Profile Diff Preview" }), pill(prev.can_apply ? "CAN APPLY" : "VALIDATION ERRORS", prev.can_apply ? "ok" : "err")])]);
      if (prev.validation_errors && prev.validation_errors.length) pCard.appendChild(el("div", { className: "banner banner-err small" }, [el("ul", { className: "gap-list" }, prev.validation_errors.map((er) => el("li", { text: er.code + " @ " + (er.path || "$") + (er.detail ? ": " + er.detail : "") })))]));
      if (needsStrip) {
        const ack = el("input", { type: "checkbox", checked: Boolean(state.profileStripAck) }); ack.addEventListener("change", () => { state.profileStripAck = ack.checked; ctx.rerender(); });
        pCard.appendChild(el("div", { className: "banner banner-warn small stack" }, [el("strong", { text: "NON_OVERRIDABLE_STRIP_WARNING (" + prev.strip_warnings.length + ")" }), el("ul", { className: "gap-list" }, prev.strip_warnings.map((w) => el("li", { text: w.kind + (w.id ? ": " + w.id : "") + (w.value ? ": " + w.value : "") }))), el("label", { className: "inline-check" }, [ack, "I understand and confirm stripping/weakening these profile bindings"])]));
      }
      pCard.appendChild(el("pre", { className: "diff-pre", text: prev.unified_diff || "(no changes)" })); root.appendChild(pCard);
    }
  }

  function renderOnboardingWizard(ctx, root) {
    const el = ctx.el, ui = ctx.ui, pill = ctx.pill, state = ctx.state, f = state.onboardForm;
    const payload = () => ({ mode: f.mode, profile_id: f.profile_id.trim() || null, docs: lines(f.docs), workflows: lines(f.workflows), classification_field: f.classification_field.trim() || null, allowed_values: csv(f.allowed_values), target_harnesses: ALL_AGENTS.filter((a) => f.harnesses[a]), project_dir: f.project_dir.trim() || null, allow_unlicensed: Boolean(f.allow_unlicensed) });
    const invalidate = () => { state.onboardPreview = null; state.onboardPreviewKey = null; state.onboardPreviewPayload = null; };
    const modeSel = ui.makeSelect(["preserve", "minimal_adaptation"], f.mode); modeSel.addEventListener("change", () => { f.mode = modeSel.value; invalidate(); ctx.rerender(); });
    const bindInp = (v, ph, s) => { const i = ui.makeInput(v, ph); i.addEventListener("input", () => { s(i.value); invalidate(); }); return i; };
    const docsTa = el("textarea", { className: "mono-area", placeholder: "One trusted doc path per line" }); docsTa.value = f.docs; docsTa.addEventListener("input", () => { f.docs = docsTa.value; invalidate(); });
    const wfTa = el("textarea", { className: "mono-area", placeholder: "Optional workflow SKILL.md paths (one per line)" }); wfTa.value = f.workflows; wfTa.addEventListener("input", () => { f.workflows = wfTa.value; invalidate(); });
    const unlChk = el("input", { type: "checkbox", checked: Boolean(f.allow_unlicensed) }); unlChk.addEventListener("change", () => { f.allow_unlicensed = unlChk.checked; invalidate(); });
    const prev = state.onboardPreview, keyMatches = Boolean(prev && state.onboardPreviewKey === JSON.stringify(payload()));
    const verifiedMap = {}; ((state.agentsData && state.agentsData.agents) || []).forEach((a) => { verifiedMap[a.id] = a.one_click_switch_allowed === true; });
    const unverifiedSelected = f.mode === "minimal_adaptation" ? ALL_AGENTS.filter((a) => f.harnesses[a] && verifiedMap[a] === false) : [];
    const canApply = Boolean(prev && keyMatches && prev.can_apply);
    root.appendChild(el("div", { className: "card stack" }, [
      el("h2", { text: "Basic Governance Onboarding Wizard (Zero-AI)" }),
      el("p", { className: "small muted", text: "References whole-file Markdown docs and runs 5-point external workflow safety checks. In minimal_adaptation mode, Studio enforces verified-only deployment for target harnesses." }),
      el("div", { className: "form-grid" }, [ui.field("mode", modeSel), ui.field("profile_id", bindInp(f.profile_id, "onboarded-profile", (v) => { f.profile_id = v; })), ui.field("classification_field", bindInp(f.classification_field, "work_class", (v) => { f.classification_field = v; })), ui.field("allowed_values (CSV)", bindInp(f.allowed_values, "development, non-development", (v) => { f.allowed_values = v; })), ui.field("project_dir", bindInp(f.project_dir, "/path/to/project", (v) => { f.project_dir = v; }))]),
      el("div", { className: "form-grid" }, [ui.field("Governance docs (paths)", docsTa), ui.field("Workflow paths (optional)", wfTa)]),
      el("div", { className: "row-wrap" }, [el("span", { className: "small muted", text: "Target harnesses:" }), ...ALL_AGENTS.map((a) => { const unv = verifiedMap[a] === false; const c = el("input", { type: "checkbox", checked: Boolean(f.harnesses[a]) }); c.addEventListener("change", () => { f.harnesses[a] = c.checked; invalidate(); ctx.rerender(); }); return el("label", { className: "inline-check" }, [c, a + (unv ? " (unverified)" : "")]); }), el("label", { className: "inline-check", style: "margin-left:10px;" }, [unlChk, "allow_unlicensed"])]),
      unverifiedSelected.length ? el("div", { className: "helper-warn", text: "Unverified harness(es) selected (" + unverifiedSelected.join(", ") + "): minimal_adaptation Apply is blocked until live_execution verification." }) : null,
      el("div", { className: "row-wrap section-sep" }, [
        ui.bindBtn("Preview Diff & Import Checks", "btn btn-sm btn-primary", async () => { try { const snap = payload(); state.onboardPreview = await ctx.apiPost("/api/onboard/preview", snap); state.onboardPreviewKey = JSON.stringify(snap); state.onboardPreviewPayload = snap; ctx.rerender(); } catch (err) { ctx.handleError("Onboarding preview failed", err); } }),
        ui.bindBtn("Confirm & Apply", "btn btn-sm btn-danger", async () => {
          if (!state.onboardPreview || state.onboardPreviewKey !== JSON.stringify(payload())) { ctx.handleError("Onboarding form changed since preview", { reason: "PREVIEW_STALE" }); ctx.rerender(); return; }
          try { const out = await ctx.apiPost("/api/onboard/apply", Object.assign({}, state.onboardPreviewPayload, { expected_before_hashes: prev.before_hashes })); ctx.showAlert("ok", "Onboarding applied", { mode: out.mode, backup_id: out.backup_id }); invalidate(); state.governanceData = await ctx.apiGet("/api/governance"); state.profileData = await ctx.apiGet("/api/profile"); ctx.rerender(); } catch (err) { ctx.handleError("Onboarding apply blocked", err); }
        }, !canApply),
      ]),
    ]));
    if (prev) {
      const oCard = el("div", { className: "card stack" }, [el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("h3", { text: "Onboarding Preview (" + prev.mode + ")" }), pill(prev.can_apply ? "CAN APPLY" : "BLOCKED", prev.can_apply ? "ok" : "err")])]);
      if (prev.blocking_issues && prev.blocking_issues.length) oCard.appendChild(el("div", { className: "banner banner-err small", text: JSON.stringify(prev.blocking_issues, null, 2) }));
      if (prev.workflow_checks && prev.workflow_checks.length) oCard.appendChild(el("div", null, [el("strong", { className: "small", text: "5-Point Workflow Import Checks" }), el("pre", { text: JSON.stringify(prev.workflow_checks, null, 2) })]));
      if (prev.catalog_diff) oCard.appendChild(el("div", null, [el("code", { text: "catalog.json diff" }), el("pre", { className: "diff-pre", text: prev.catalog_diff })]));
      if (prev.profile_diff) oCard.appendChild(el("div", null, [el("code", { text: "profile.json diff" }), el("pre", { className: "diff-pre", text: prev.profile_diff })]));
      if (prev.adapter_plans && prev.adapter_plans.length) oCard.appendChild(el("div", null, [el("code", { text: "Adapter plans (" + prev.adapter_plans.length + ")" }), el("pre", { text: JSON.stringify(prev.adapter_plans, null, 2) })]));
      root.appendChild(oCard);
    }
  }

  function renderAgentsView(ctx, root) {
    const el = ctx.el, ui = ctx.ui, pill = ctx.pill, state = ctx.state, data = state.agentsData;
    if (!data) return;
    const curScope = () => state.adapterScope || "project";
    const curProj = () => String(state.adapterProjectDir || "").trim();
    const scope = curScope(), projDir = curProj();
    const scopeSel = ui.makeSelect(["project", "global"], scope); scopeSel.addEventListener("change", () => { state.adapterScope = scopeSel.value; ctx.rerender(); });
    const projIn = ui.makeInput(projDir, "/path/to/project"); projIn.style.minWidth = "260px";
    projIn.addEventListener("input", () => { state.adapterProjectDir = projIn.value; });
    projIn.addEventListener("change", () => { ctx.rerender(); });
    root.appendChild(el("div", { className: "banner banner-info small", text: "Verified-Only Adapter Switch: Preview Diff is read-only for all 4 adapters. One-Click Deploy uses the selected scope's preview gate (or global baseline before preview) and stays strictly disabled unless one_click_switch_allowed === true." }));
    root.appendChild(el("div", { className: "toolbar card" }, [ui.field("Scope", scopeSel), scope === "project" ? ui.field("project_dir", projIn) : el("span", { className: "helper-warn", text: "Global scope mutates home instruction files; explicit confirmation required." })]));

    root.appendChild(el("div", { className: "grid-cards" }, (data.agents || []).map((ag) => {
      const bKey = backupKey(ag.id, scope, projDir), pv = state.adapterPreviews[bKey];
      const allowed = pv && typeof pv.one_click_switch_allowed === "boolean" ? pv.one_click_switch_allowed === true : ag.one_click_switch_allowed === true;
      const bkpIn = ui.makeInput(state.adapterBackups[bKey] || "", "backup_id"); bkpIn.style.minWidth = "140px";
      bkpIn.addEventListener("input", () => { state.adapterBackups[backupKey(ag.id, curScope(), curProj())] = bkpIn.value; });
      const card = el("div", { className: "card stack" }, [
        el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [el("h2", { text: ag.name }), el("div", { className: "row-wrap" }, [pill((pv ? pv.verification_state : ag.verification_state) === "verified" ? "verified" : "unverified", (pv ? pv.verification_state : ag.verification_state) === "verified" ? "ok" : "warn"), pill(String(ag.status || "unknown").toUpperCase(), allowed ? "ok" : "neutral")])]),
        el("div", { className: "kv-grid" }, [
          el("div", { className: "kv-key", text: "Installed / Version" }), el("span", { text: ag.installed ? (ag.version || ag.binary_path) : "Not found" }),
          el("div", { className: "kv-key", text: ag.native_entry_label }), el("code", { text: ag.native_entry_path }),
          el("div", { className: "kv-key", text: "Evidence Ref" }), el("code", { text: ag.evidence_ref || "None recorded" }),
          el("div", { className: "kv-key", text: "One-Click Switch" }), pill(allowed ? "ALLOWED" : "DISABLED (UNVERIFIED)", allowed ? "ok" : "err"),
        ]),
        ag.drift_reasons && ag.drift_reasons.length ? el("ul", { className: "small muted" }, ag.drift_reasons.map((x) => el("li", { text: x }))) : null,
        ag.conflicts && ag.conflicts.length ? el("ul", { className: "small" }, ag.conflicts.map((c) => el("li", { text: (c.code || "CONFLICT") + ": " + (c.detail || c.path || "") }))) : null,
        el("div", { className: "row-wrap" }, [
          ui.bindBtn("Preview Diff", "btn btn-sm", async () => {
            const sc = curScope(), pd = curProj(), k = backupKey(ag.id, sc, pd);
            try { const req = { agent: ag.id, action: "preview", scope: sc }; if (sc === "project") req.project_dir = pd; state.adapterPreviews[k] = await ctx.apiPost("/api/adapters/switch", req); ctx.rerender(); } catch (err) { ctx.handleError("Preview failed for " + ag.name, err); }
          }),
          ui.bindBtn("One-Click Deploy", "btn btn-sm btn-primary", async () => {
            if (!allowed) return;
            const sc = curScope(), pd = curProj(), k = backupKey(ag.id, sc, pd);
            try {
              const req = { agent: ag.id, action: "preview", scope: sc }; if (sc === "project") req.project_dir = pd;
              const fresh = await ctx.apiPost("/api/adapters/switch", req); state.adapterPreviews[k] = fresh;
              if (fresh.one_click_switch_allowed !== true) { ctx.handleError("Deploy disabled for selected scope", { reason: "UNVERIFIED_HARNESS", status: fresh.verification_state }); ctx.rerender(); return; }
              const ftChk = el("input", { type: "checkbox" }), glChk = el("input", { type: "checkbox" });
              ctx.openModal("Deploy Adapter: " + ag.name, el("div", { className: "stack" }, [
                el("code", { className: "small", text: "target: " + fresh.target_path + " · before_sha256: " + (fresh.before_sha256 || "null") }),
                el("pre", { className: "diff-pre", text: fresh.unified_diff || "(no changes)" }),
                fresh.is_first_takeover ? el("label", { className: "inline-check" }, [ftChk, "Confirm first takeover of existing file"]) : null,
                sc === "global" ? el("label", { className: "inline-check" }, [glChk, "Confirm allow_global_scope=true"]) : null,
              ]), [
                ui.bindBtn("Cancel", "btn", ctx.closeModal),
                ui.bindBtn("Confirm Deploy", "btn btn-primary", async () => {
                  ctx.closeModal();
                  try {
                    const dep = { agent: ag.id, action: "deploy", scope: sc, expected_before_sha256: fresh.before_sha256 };
                    if (sc === "project") dep.project_dir = pd;
                    if (fresh.is_first_takeover) dep.confirm_first_takeover = ftChk.checked;
                    if (sc === "global") dep.allow_global_scope = glChk.checked;
                    const res = await ctx.apiPost("/api/adapters/switch", dep);
                    if (res.backup_id) state.adapterBackups[k] = res.backup_id;
                    ctx.showAlert("ok", "Deployed " + ag.name, { backup_id: res.backup_id, target_path: res.target_path });
                    state.agentsData = await ctx.apiGet("/api/agents"); ctx.rerender();
                  } catch (err) { ctx.handleError("Deploy blocked", err); }
                }),
              ], true);
            } catch (err) { ctx.handleError("Deploy preview failed", err); }
          }, !allowed),
        ]),
        !allowed ? el("div", { className: "helper-warn", text: "Disabled (unverified): requires live_execution verification & zero blocking conflicts for the selected scope." }) : null,
        el("div", { className: "row-wrap" }, [bkpIn, ui.bindBtn("Restore Backup", "btn btn-sm", () => {
          const sc = curScope(), pd = curProj(), k = backupKey(ag.id, sc, pd), bid = String(state.adapterBackups[k] || bkpIn.value || "").trim();
          const runRestore = async (allowGlobal) => {
            try {
              const req = { agent: ag.id, action: "restore", scope: sc, backup_id: bid };
              if (sc === "project") req.project_dir = pd;
              if (allowGlobal) req.allow_global_scope = true;
              const out = await ctx.apiPost("/api/adapters/switch", req);
              ctx.showAlert("ok", "Restored " + ag.name, out); state.agentsData = await ctx.apiGet("/api/agents"); ctx.rerender();
            } catch (err) { ctx.handleError("Restore blocked", err); }
          };
          if (sc === "global") {
            const glR = el("input", { type: "checkbox" });
            ctx.openModal("Confirm Global Restore: " + ag.name, el("div", { className: "stack" }, [el("code", { className: "small", text: "backup_id: " + bid }), el("label", { className: "inline-check" }, [glR, "Confirm allow_global_scope=true"])]), [ui.bindBtn("Cancel", "btn", ctx.closeModal), ui.bindBtn("Restore", "btn btn-primary", () => { ctx.closeModal(); runRestore(glR.checked); })]);
          } else runRestore(false);
        }, !(state.adapterBackups[bKey] || "").trim())]),
      ]);
      if (pv) card.appendChild(el("div", { className: "section-sep stack" }, [el("div", { className: "small", text: "Bytes: " + pv.projected_bytes + "/" + pv.byte_limit + (pv.is_first_takeover ? " · First takeover" : "") }), el("div", { className: "small muted", text: "Precedence: " + (Array.isArray(pv.precedence_chain) ? pv.precedence_chain.join(" > ") : "N/A") }), el("pre", { className: "diff-pre", text: pv.unified_diff || "(no changes)" })]));
      return card;
    })));
  }

  window.AGCStudioD3 = { backupKey, serializeProfileDraft, renderProfileDesigner, renderOnboardingWizard, renderAgentsView };
})();
