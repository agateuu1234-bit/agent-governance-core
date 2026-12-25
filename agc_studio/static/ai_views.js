(function () {
  "use strict";

  const AI_TASKS = ["extract-workflow", "refactor", "conflict-hints", "root-cause", "optimize-prompt"];

  function splitLines(text) {
    return String(text || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  }
  function bindBtn(el, label, cls, fn, disabled) {
    const b = el("button", { className: cls, type: "button", disabled: Boolean(disabled), text: label });
    if (fn) b.addEventListener("click", fn);
    return b;
  }
  function field(el, label, ctrl) {
    return el("label", { className: "field-stack" }, [el("span", { text: label }), ctrl]);
  }
  function makeInput(el, val, placeholder) {
    const inp = el("input", { type: "text", placeholder: placeholder || "" });
    inp.value = val === undefined || val === null ? "" : String(val);
    return inp;
  }
  function makeSelect(el, options, val) {
    const s = el("select", null, options.map((o) => el("option", { value: o, text: o })));
    s.value = val || options[0] || "";
    return s;
  }

  function sampleAbFixture() {
    const ctrl = { harness: "omp", model: "kimi-for-coding", effort: "low", sandbox: "read-only" };
    const cases = [
      { case_id: "c1", prompt: "Verify unit tests", input_digest: "aaa", expected_checks: ["unittest"] },
      { case_id: "c2", prompt: "Verify review gate", input_digest: "bbb", expected_checks: ["review"] },
    ];
    return {
      baseline: {
        control_env: ctrl,
        cases: [
          Object.assign({}, cases[0], { counts: { E: 1, M: 0, U: 0, NA: 0, AU: 0 }, input_tokens: 1200, output_tokens: 200, total_tokens: 1400, tool_calls: 3, ai_calls: 1 }),
          Object.assign({}, cases[1], { counts: { E: 0, M: 1, U: 0, NA: 0, AU: 0 }, input_tokens: 1000, output_tokens: 150, total_tokens: 1150, tool_calls: 2, ai_calls: 1 }),
        ],
      },
      candidate: {
        control_env: ctrl,
        cases: [
          Object.assign({}, cases[0], { counts: { E: 1, M: 0, U: 0, NA: 0, AU: 0 }, input_tokens: 900, output_tokens: 180, total_tokens: 1080, tool_calls: 2, ai_calls: 1 }),
          Object.assign({}, cases[1], { counts: { E: 1, M: 0, U: 0, NA: 0, AU: 0 }, input_tokens: 850, output_tokens: 140, total_tokens: 990, tool_calls: 2, ai_calls: 1 }),
        ],
      },
      cases,
    };
  }

  function buildAiPayloads(form) {
    const paths = splitLines(form.inputs);
    const common = {
      task: form.task,
      backend: form.backend || "omp",
      model: (form.model || "default").trim() || "default",
    };
    if ((form.endpoint || "").trim()) common.endpoint = form.endpoint.trim();

    const plan = Object.assign({}, common, { ai_opt_in: Boolean(form.ai_opt_in) });
    const propose = Object.assign({}, common, { ai_opt_in: true });
    let reportObj = null;
    if ((form.task === "root-cause" || form.task === "optimize-prompt") && (form.report || "").trim()) {
      reportObj = JSON.parse(form.report);
      plan.report = reportObj;
      propose.report = reportObj;
    }
    if (form.task === "extract-workflow") {
      const src = paths[0] || "";
      plan.inputs = src ? [src] : [];
      plan.source = src;
      propose.source = src;
    } else if (form.task === "optimize-prompt") {
      const tgt = (form.target || "").trim();
      plan.target = tgt;
      propose.target = tgt;
      if (paths.length) plan.inputs = paths;
    } else {
      plan.inputs = paths;
      plan.docs = paths;
      propose.docs = paths;
    }
    return { plan, propose };
  }

  function fmtNum(val) {
    if (val === null || val === undefined) return "N/A";
    if (typeof val === "number") return Number.isInteger(val) ? String(val) : val.toFixed(3);
    return String(val);
  }

  function renderAiPlanPanel(ctx, root) {
    const el = ctx.el, pill = ctx.pill, state = ctx.state, f = state.aiForm;
    const card = el("div", { className: "card stack" }, [
      el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
        el("h2", { text: "AI-min Plan & Diff-Only Proposal" }),
        pill(f.ai_opt_in ? "OPT-IN CHECKED" : "DEFAULT OFF", f.ai_opt_in ? "warn" : "ok"),
      ]),
    ]);
    const taskSel = makeSelect(el, AI_TASKS, f.task); taskSel.addEventListener("change", () => { f.task = taskSel.value; ctx.rerender(); });
    const backSel = makeSelect(el, ["omp", "local_http"], f.backend); backSel.addEventListener("change", () => { f.backend = backSel.value; ctx.rerender(); });
    const modIn = makeInput(el, f.model, "default"); modIn.addEventListener("input", () => { f.model = modIn.value; });
    const epIn = makeInput(el, f.endpoint, "http://127.0.0.1:11434/..."); epIn.addEventListener("input", () => { f.endpoint = epIn.value; });
    const tgtIn = makeInput(el, f.target, "Target doc path (optimize-prompt)"); tgtIn.addEventListener("input", () => { f.target = tgtIn.value; });
    const inTa = el("textarea", { className: "mono-area", placeholder: "Input file paths (one per line)" }); inTa.value = f.inputs; inTa.addEventListener("input", () => { f.inputs = inTa.value; });
    const repTa = el("textarea", { className: "mono-area", placeholder: "Analyze / root-cause report JSON" }); repTa.value = f.report; repTa.addEventListener("input", () => { f.report = repTa.value; });
    const optChk = el("input", { type: "checkbox", checked: Boolean(f.ai_opt_in) });
    optChk.addEventListener("change", () => { f.ai_opt_in = optChk.checked; ctx.rerender(); });

    card.appendChild(el("div", { className: "form-grid" }, [
      field(el, "task", taskSel),
      field(el, "backend", backSel),
      field(el, "model", modIn),
      f.backend === "local_http" ? field(el, "endpoint", epIn) : null,
      f.task === "optimize-prompt" ? field(el, "target", tgtIn) : null,
    ]));
    card.appendChild(field(el, f.task === "extract-workflow" ? "source file path" : "input / doc paths (one per line)", inTa));
    if (f.task === "root-cause" || f.task === "optimize-prompt") card.appendChild(field(el, "report JSON", repTa));
    card.appendChild(el("label", { className: "inline-check" }, [optChk, "Explicit opt-in: allow optional advisory AI call (ai_opt_in=true; default OFF)"]));

    card.appendChild(el("div", { className: "row-wrap section-sep" }, [
      bindBtn(el, "Dry-Run Plan (0 AI Calls)", "btn btn-sm btn-primary", async () => {
        try {
          const built = buildAiPayloads(f);
          state.aiPlan = await ctx.apiPost("/api/ai/plan", built.plan);
          ctx.rerender();
        } catch (err) { ctx.handleError("AI plan failed", err); }
      }),
      bindBtn(el, "Generate Diff Proposal", "btn btn-sm", async () => {
        if (!f.ai_opt_in) return;
        try {
          const built = buildAiPayloads(f);
          if (state.aiPlan && state.aiPlan.plan_digest) built.propose.expected_plan_digest = state.aiPlan.plan_digest;
          const res = await ctx.apiPost("/api/ai/propose", built.propose);
          state.aiProposalResult = res;
          const extracted = res.proposal || (Array.isArray(res.proposals) && res.proposals[0] && res.proposals[0].proposal) || null;
          if (extracted) state.aiProposalJson = JSON.stringify(extracted, null, 2);
          ctx.rerender();
        } catch (err) { ctx.handleError("AI proposal blocked", err); }
      }, !f.ai_opt_in),
    ]));

    if (state.aiPlan) {
      const p = state.aiPlan;
      card.appendChild(el("div", { className: "section-sep kv-grid" }, [
        el("div", { className: "kv-key", text: "plan_digest" }), el("code", { text: p.plan_digest }),
        el("div", { className: "kv-key", text: "input_files" }), el("code", { text: (p.input_files || []).join(", ") }),
        el("div", { className: "kv-key", text: "bytes / prompt" }), el("span", { text: p.total_bytes + " B / " + p.prompt_bytes + " B (~" + p.estimated_input_tokens + " tokens)" }),
        el("div", { className: "kv-key", text: "quota_impact" }), el("span", { text: String(p.quota_impact) }),
        el("div", { className: "kv-key", text: "cache" }), pill((p.cache_hit ? "HIT (0 calls)" : "MISS (" + p.ai_calls_needed + " call)") + " · " + String(p.cache_key || "").slice(0, 12), p.cache_hit ? "ok" : "warn"),
      ]));
    }
    if (state.aiProposalResult) {
      card.appendChild(el("div", { className: "section-sep stack" }, [
        el("strong", { className: "small", text: "Advisory Proposal Output (Read-Only)" }),
        el("pre", { text: JSON.stringify(state.aiProposalResult, null, 2) }),
      ]));
    }

    const propTa = el("textarea", { className: "mono-area", placeholder: '{"target_path": "...", "expected_before_sha256": "...", "proposed_content": "..."}' });
    propTa.value = state.aiProposalJson || "";
    propTa.addEventListener("input", () => { state.aiProposalJson = propTa.value; });
    card.appendChild(el("div", { className: "section-sep stack" }, [
      el("strong", { className: "small", text: "Deterministic Proposal Validator (Never Auto-Applies)" }),
      propTa,
      el("div", { className: "row-wrap" }, [
        bindBtn(el, "Validate Proposal Deterministically", "btn btn-sm", async () => {
          try {
            const parsed = JSON.parse(state.aiProposalJson || "{}");
            state.aiValidation = await ctx.apiPost("/api/ai/validate-proposal", { proposal: parsed });
            ctx.rerender();
          } catch (err) { ctx.handleError("Proposal validation failed", err); }
        }),
      ]),
    ]));
    if (state.aiValidation) {
      const v = state.aiValidation;
      card.appendChild(el("div", { className: "section-sep stack" }, [
        el("div", { className: "row-wrap" }, [
          pill(v.valid ? "VALID" : "INVALID", v.valid ? "ok" : "err"),
          pill("policy: " + v.target_policy, "neutral"),
          v.requires_strip_confirmation ? pill("STRIP CONFIRM REQUIRED", "warn") : null,
        ]),
        el("code", { className: "small", text: "target: " + v.target_path + " · confirmation_digest: " + v.confirmation_digest }),
        v.errors && v.errors.length ? el("div", { className: "banner banner-err small", text: JSON.stringify(v.errors, null, 2) }) : null,
        v.warnings && v.warnings.length ? el("div", { className: "banner banner-warn small", text: JSON.stringify(v.warnings, null, 2) }) : null,
        v.diff ? el("pre", { className: "diff-pre", text: v.diff }) : null,
      ]));
    }
    root.appendChild(card);
  }

  function renderBenchmarkPanel(ctx, root) {
    const el = ctx.el, pill = ctx.pill, state = ctx.state;
    const baseTa = el("textarea", { className: "mono-area", placeholder: "Baseline run JSON" });
    baseTa.value = state.abBaselineJson || ""; baseTa.addEventListener("input", () => { state.abBaselineJson = baseTa.value; });
    const candTa = el("textarea", { className: "mono-area", placeholder: "Candidate run JSON" });
    candTa.value = state.abCandidateJson || ""; candTa.addEventListener("input", () => { state.abCandidateJson = candTa.value; });
    const casesTa = el("textarea", { className: "mono-area", placeholder: "Optional canonical cases manifest JSON" });
    casesTa.value = state.abCasesJson || ""; casesTa.addEventListener("input", () => { state.abCasesJson = casesTa.value; });

    const card = el("div", { className: "card stack" }, [
      el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
        el("h2", { text: "Controlled Fixed-Case A/B Benchmark Comparator" }),
        bindBtn(el, "Load Sample Fixture", "btn btn-sm", () => {
          const fx = sampleAbFixture();
          state.abBaselineJson = JSON.stringify(fx.baseline, null, 2);
          state.abCandidateJson = JSON.stringify(fx.candidate, null, 2);
          state.abCasesJson = JSON.stringify(fx.cases, null, 2);
          state.abError = null; ctx.rerender();
        }),
      ]),
      el("div", { className: "form-grid" }, [field(el, "Baseline Run JSON", baseTa), field(el, "Candidate Run JSON", candTa)]),
      field(el, "Cases Manifest JSON (optional)", casesTa),
      el("div", { className: "row-wrap" }, [
        bindBtn(el, "Compare A/B", "btn btn-sm btn-primary", async () => {
          state.abError = null; state.abResult = null;
          try {
            const body = { baseline: JSON.parse(state.abBaselineJson || "{}"), candidate: JSON.parse(state.abCandidateJson || "{}") };
            if ((state.abCasesJson || "").trim()) body.cases = JSON.parse(state.abCasesJson);
            state.abResult = await ctx.apiPost("/api/benchmark/compare", body);
            ctx.rerender();
          } catch (err) {
            state.abError = err;
            ctx.handleError("A/B benchmark failed", err);
            ctx.rerender();
          }
        }),
      ]),
    ]);
    if (state.abError) {
      const reason = (state.abError && state.abError.reason) || "BENCHMARK_ERROR";
      card.appendChild(el("div", { className: "banner banner-err small" }, [
        el("strong", { text: "Fail-Closed Benchmark Rejection: " + reason }),
        el("pre", { text: JSON.stringify(state.abError, null, 2) }),
      ]));
    }
    if (state.abResult) {
      const r = state.abResult, b = r.baseline || {}, c = r.candidate || {}, sd = r.status_deltas || {}, cd = r.cost_deltas || {};
      const ce = r.control_env || {};
      card.appendChild(el("div", { className: "section-sep stack" }, [
        el("div", { className: "row-wrap" }, [
          pill("n = " + r.n, "accent"),
          pill("harness=" + ce.harness, "neutral"), pill("model=" + ce.model, "neutral"), pill("effort=" + ce.effort, "neutral"), pill("sandbox=" + ce.sandbox, "neutral"),
          pill("regressions: " + (r.regressions || []).length, (r.regressions || []).length ? "err" : "ok"),
        ]),
        el("table", null, [
          el("thead", null, [el("tr", null, [el("th", { text: "Metric" }), el("th", { text: "Baseline" }), el("th", { text: "Candidate" }), el("th", { text: "Delta" })])]),
          el("tbody", null, ["E", "M", "U", "NA", "AU", "A"].map((k) => {
            const d = sd[k] || 0;
            const cls = d === 0 ? "" : (k === "E" ? (d > 0 ? "delta-pos" : "delta-neg") : (k === "M" || k === "U" ? (d < 0 ? "delta-pos" : "delta-neg") : ""));
            return el("tr", null, [el("td", { text: k }), el("td", { text: String((b.counts || {})[k]) }), el("td", { text: String((c.counts || {})[k]) }), el("td", { className: cls, text: (d > 0 ? "+" : "") + d })]);
          }).concat([
            el("tr", null, [el("td", { text: "evidence_coverage" }), el("td", { text: fmtNum(r.evidence_coverage_baseline) }), el("td", { text: fmtNum(r.evidence_coverage_candidate) }), el("td", { text: fmtNum(r.evidence_coverage_delta) })]),
            el("tr", null, [el("td", { text: "execution_rate_delta / miss_rate_delta" }), el("td", { text: "—" }), el("td", { text: "—" }), el("td", { text: fmtNum(r.execution_rate_delta) + " / " + fmtNum(r.miss_rate_delta) })]),
          ])),
        ]),
        el("div", { className: "small muted", text: "Cost deltas: " + Object.keys(cd).map((k) => k + "=" + fmtNum(cd[k])).join(" · ") }),
        (r.regressions || []).length ? el("pre", { text: JSON.stringify(r.regressions, null, 2) }) : null,
      ]));
    }
    root.appendChild(card);
  }

  function renderAiView(ctx, root) {
    ctx.clear(root);
    root.appendChild(ctx.el("div", { className: "banner banner-warn small" }, [
      ctx.el("strong", { text: "Optional Local AI (Default OFF): " }),
      "Advisory diff-only proposals; NEVER overrides deterministic E/M/U verdicts or counts as independent Review PASS.",
    ]));
    renderAiPlanPanel(ctx, root);
    renderBenchmarkPanel(ctx, root);
  }

  window.AGCStudioAI = {
    buildAiPayloads,
    sampleAbFixture,
    renderAiView,
  };
})();
