(function () {
  "use strict";

  const VIEW_TITLES = {
    overview: "Overview",
    skills: "Skills Library",
    discover: "Discover & Install",
    workflows: "Workflows & Dependency Graph",
    governance: "Governance & Settings",
    agents: "Agents Integration Diagnostics",
    history: "History & Integrity Verification",
  };

  const state = {
    view: "overview",
    overview: null,
    skills: [],
    selectedSkill: null,
    skillFiles: [],
    activeSkillFile: null,
    activeSkillContent: null,
    skillFilters: { q: "", ownership: "", source_root: "", sort: "name" },
    discoverSource: "",
    discoverQuery: "",
    discoverDomain: "",
    discoverSeq: 0,
    inspectSeq: 0,
    discoverResults: null,
    inspectedSkill: null,
    inspectedSourceInput: "",
    workflowsData: null,
    selectedWorkflow: null,
    workflowDoc: null,
    graphHighlight: null,
    governanceData: null,
    selectedGovDoc: null,
    agentsData: null,
    historyData: null,
    lastVerifyResult: null,
  };

  function csrfToken() {
    const meta = document.querySelector('meta[name="agc-csrf"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v === undefined || v === null) return;
        if (k === "className") node.className = v;
        else if (k === "text") node.textContent = String(v);
        else if (k.startsWith("on") && typeof v === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else if (k === "disabled" || k === "checked") {
          node[k] = Boolean(v);
        } else {
          node.setAttribute(k, String(v));
        }
      });
    }
    if (children !== undefined) {
      const list = Array.isArray(children) ? children : [children];
      list.forEach((c) => {
        if (c === undefined || c === null) return;
        if (typeof c === "string" || typeof c === "number") {
          node.appendChild(document.createTextNode(String(c)));
        } else {
          node.appendChild(c);
        }
      });
    }
    return node;
  }

  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function svgEl(tag, attrs) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    if (attrs) {
      Object.keys(attrs).forEach((k) => node.setAttribute(k, String(attrs[k])));
    }
    return node;
  }

  function pill(text, tone) {
    return el("span", { className: "pill pill-" + (tone || "neutral"), text });
  }

  function showAlert(kind, title, detailPayload) {
    const region = document.getElementById("alert-region");
    clear(region);
    const box = el("div", { className: "banner banner-" + kind });
    const head = el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
      el("strong", { text: title }),
      el("button", { className: "btn btn-sm btn-ghost", text: "Dismiss", onClick: () => clear(region) }),
    ]);
    box.appendChild(head);
    if (detailPayload) {
      const text = typeof detailPayload === "string" ? detailPayload : JSON.stringify(detailPayload, null, 2);
      box.appendChild(el("div", { className: "small", style: "margin-top:4px;font-family:var(--mono);white-space:pre-wrap;", text }));
    }
    region.appendChild(box);
  }

  async function apiGet(url) {
    const res = await fetch(url, { credentials: "same-origin" });
    const data = await res.json();
    if (!res.ok) throw data;
    return data;
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-AGC-CSRF": csrfToken(),
      },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json();
    if (!res.ok) throw data;
    return data;
  }

  function openModal(title, bodyNode, actions) {
    const backdrop = document.getElementById("modal-backdrop");
    document.getElementById("modal-title").textContent = title;
    const body = document.getElementById("modal-body");
    const act = document.getElementById("modal-actions");
    clear(body);
    clear(act);
    body.appendChild(bodyNode);
    actions.forEach((a) => act.appendChild(a));
    backdrop.classList.remove("hidden");
  }

  function closeModal() {
    document.getElementById("modal-backdrop").classList.add("hidden");
  }

  function formatBlockedError(err) {
    if (!err || typeof err !== "object") return String(err || "Unknown error");
    const reason = err.reason || err.status || "ERROR";
    const copy = Object.assign({}, err);
    delete copy.status;
    delete copy.reason;
    delete copy.is_authorization_or_pass;
    return { reason, details: copy };
  }

  function handleError(prefix, err) {
    const parsed = formatBlockedError(err);
    showAlert("err", prefix + ": " + parsed.reason, Object.keys(parsed.details).length ? parsed.details : null);
  }

  function updateTopbarSubtitle() {
    if (!state.overview) return;
    const ov = state.overview;
    document.getElementById("topbar-subtitle").textContent =
      "Central Library: " + ov.library_path + " · " + ov.counts.total + " skills (" + ov.counts.managed + " managed)";
  }

  async function refreshAll(keepSelected) {
    const prevName = keepSelected && state.selectedSkill ? state.selectedSkill.name : null;
    const [overviewRes, skillsRes] = await Promise.allSettled([
      apiGet("/api/overview"),
      apiGet("/api/skills?" + new URLSearchParams(state.skillFilters).toString()),
    ]);
    let failed = null;
    if (overviewRes.status === "fulfilled") {
      state.overview = overviewRes.value;
    } else {
      failed = overviewRes.reason;
    }
    if (skillsRes.status === "fulfilled") {
      state.skills = skillsRes.value.skills || [];
      if (prevName) {
        state.selectedSkill = state.skills.find((s) => s.name === prevName) || null;
      }
    } else {
      state.skills = [];
      state.selectedSkill = null;
      if (!failed) {
        failed = skillsRes.reason;
      }
    }
    updateTopbarSubtitle();
    renderCurrentView();
    if (failed) {
      handleError("Failed to refresh studio state", failed);
    }
  }

  async function ensureViewLoaded(view) {
    try {
      if (view === "overview" || view === "skills") {
        await refreshAll(true);
        if (view === "skills" && !state.selectedSkill && state.skills.length) {
          await selectSkill(state.skills[0]);
          return;
        }
      } else {
        if (!state.overview) {
          state.overview = await apiGet("/api/overview");
          updateTopbarSubtitle();
        }
        if (view === "workflows") {
          state.workflowsData = await apiGet("/api/workflows");
          if (!state.selectedWorkflow && state.workflowsData.workflows.length) {
            await selectWorkflow(state.workflowsData.workflows[0].name);
            return;
          }
        } else if (view === "governance") {
          state.governanceData = await apiGet("/api/governance");
          const docs = state.governanceData.documents || [];
          const firstDoc = docs.find((d) => d.exists);
          if (!state.selectedGovDoc && firstDoc) {
            await selectGovDoc(firstDoc.id);
            return;
          }
        } else if (view === "agents") {
          state.agentsData = await apiGet("/api/agents");
        } else if (view === "history") {
          state.historyData = await apiGet("/api/history");
        }
      }
      renderCurrentView();
    } catch (err) {
      handleError("Load error", err);
    }
  }

  function switchView(view) {
    if (!VIEW_TITLES[view]) view = "overview";
    state.view = view;
    if (window.location.hash !== "#" + view) {
      history.replaceState(null, "", "#" + view);
    }
    document.querySelectorAll(".nav-item").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-view") === view);
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === "view-" + view);
    });
    document.getElementById("view-title").textContent = VIEW_TITLES[view];
    ensureViewLoaded(view);
  }

  function renderCurrentView() {
    if (state.view === "overview") renderOverview();
    else if (state.view === "skills") renderSkills();
    else if (state.view === "discover") renderDiscover();
    else if (state.view === "workflows") renderWorkflows();
    else if (state.view === "governance") renderGovernance();
    else if (state.view === "agents") renderAgents();
    else if (state.view === "history") renderHistory();
  }

  function renderOverview() {
    const root = document.getElementById("view-overview");
    clear(root);
    const ov = state.overview;
    if (!ov) return;

    const advisory = el("div", { className: "banner banner-info" }, [
      el("strong", { text: "Advisory Governance UI · Single Source of Truth" }),
      el("div", { className: "small", style: "margin-top:4px;", text: ov.advisory_note + " " + ov.platform_note }),
    ]);
    root.appendChild(advisory);

    const verStatus = (ov.verify && ov.verify.status) || "UNKNOWN";
    const verTone = verStatus === "VERIFIED" ? "ok" : verStatus === "DRIFTED" ? "warn" : "err";
    const kpis = el("div", { className: "grid-kpi" }, [
      el("div", { className: "card" }, [el("div", { className: "kpi-label", text: "Discoverable Skills" }), el("div", { className: "kpi-value", text: ov.counts.total })]),
      el("div", { className: "card" }, [el("div", { className: "kpi-label", text: "Managed (Locked)" }), el("div", { className: "kpi-value", text: ov.counts.managed })]),
      el("div", { className: "card" }, [el("div", { className: "kpi-label", text: "Unmanaged Library" }), el("div", { className: "kpi-value", text: ov.counts.unmanaged_library })]),
      el("div", { className: "card" }, [el("div", { className: "kpi-label", text: "External (Read-Only)" }), el("div", { className: "kpi-value", text: ov.counts.external })]),
      el("div", { className: "card" }, [el("div", { className: "kpi-label", text: "Workflows" }), el("div", { className: "kpi-value", text: ov.counts.workflows })]),
      el("div", { className: "card" }, [el("div", { className: "kpi-label", text: "Integrity State" }), el("div", { style: "margin-top:10px;" }, [pill(verStatus, verTone)])]),
    ]);
    root.appendChild(kpis);

    const grid = el("div", { className: "grid-2" });
    const consistency = ov.release_consistency;
    const versionNodes = [el("span", { text: ov.installed_version || "Isolated / Custom Library" })];
    if (consistency && !consistency.consistent) {
      const reasons = (consistency.mismatches || []).join("; ") || "Release mismatch detected";
      versionNodes.push(" ");
      versionNodes.push(pill("Mismatch: " + reasons, "warn"));
    }
    const libCard = el("div", { className: "card" }, [
      el("h2", { text: "Central Library & Trusted Source Roots" }),
      el("div", { className: "kv-grid" }, [
        el("div", { className: "kv-key", text: "Package Version" }),
        el("code", { text: ov.package_version || "unknown" }),
        el("div", { className: "kv-key", text: "Active Release" }),
        el("code", { text: ov.active_release || "N/A" }),
        el("div", { className: "kv-key", text: "Library Path" }),
        el("code", { text: ov.library_path }),
        el("div", { className: "kv-key", text: "Installed Version" }),
        el("span", null, versionNodes),
        el("div", { className: "kv-key", text: "Pinned Commit" }),
        el("code", { text: ov.pinned_commit || "N/A" }),
      ]),
      el("h3", { text: "Registered Source Roots", style: "margin-top:14px;" }),
      el("table", null, [
        el("thead", null, [el("tr", null, [el("th", { text: "Alias" }), el("th", { text: "Path" }), el("th", { text: "Scope" })])]),
        el("tbody", null, Object.keys(ov.source_roots).map((alias) => el("tr", null, [
          el("td", null, [el("code", { text: alias })]),
          el("td", null, [el("code", { text: ov.source_roots[alias] })]),
          el("td", null, [pill(alias === "library" ? "Central Library" : "External Read-Only", alias === "library" ? "accent" : "neutral")]),
        ]))),
      ]),
    ]);

    const ver = ov.verify || {};
    const verCard = el("div", { className: "card" }, [
      el("h2", { text: "Integrity & Boundary Summary" }),
      el("div", { className: "stack" }, [
        el("div", { className: "row-wrap" }, [
          pill("Verified: " + (ver.verified ? ver.verified.length : 0), "ok"),
          pill("Drifted: " + (ver.drifted ? ver.drifted.length : 0), ver.drifted && ver.drifted.length ? "err" : "neutral"),
          pill("Missing: " + (ver.missing ? ver.missing.length : 0), ver.missing && ver.missing.length ? "err" : "neutral"),
        ]),
        el("p", { className: "small muted", text: "All compatible Agents read directly from the same Central Library — zero Agent x Skill copy matrix." }),
        el("div", { className: "row-wrap" }, [
          el("button", { className: "btn btn-primary btn-sm", text: "Browse Skills Library", onClick: () => switchView("skills") }),
          el("button", { className: "btn btn-sm", text: "Discover External Repo", onClick: () => switchView("discover") }),
          el("button", { className: "btn btn-sm", text: "Check Agents Status", onClick: () => switchView("agents") }),
        ]),
      ]),
    ]);
    grid.appendChild(libCard);
    grid.appendChild(verCard);
    root.appendChild(grid);
  }

  function ownershipPill(own) {
    if (own === "managed") return pill("managed", "ok");
    if (own === "unmanaged_library") return pill("unmanaged_library", "warn");
    return pill("external (read-only)", "neutral");
  }

  async function selectSkill(sk) {
    state.selectedSkill = sk;
    state.skillFiles = [];
    state.activeSkillFile = null;
    state.activeSkillContent = null;
    renderSkills();
    try {
      const filesResp = await apiGet("/api/skills/" + encodeURIComponent(sk.name) + "/files");
      state.skillFiles = filesResp.files || [];
      if (state.skillFiles.length) {
        const preferred = state.skillFiles.find((f) => f.rel_path === "SKILL.md") || state.skillFiles[0];
        await loadSkillFile(sk.name, preferred.rel_path);
        return;
      }
      renderSkills();
    } catch (err) {
      handleError("Failed to inspect skill files", err);
    }
  }

  async function loadSkillFile(skillName, relPath) {
    try {
      const resp = await apiGet("/api/skills/" + encodeURIComponent(skillName) + "/file?path=" + encodeURIComponent(relPath));
      state.activeSkillFile = relPath;
      state.activeSkillContent = resp;
      renderSkills();
    } catch (err) {
      handleError("Failed to read file " + relPath, err);
    }
  }

  function openAdoptModal(sk) {
    const chk = el("input", { type: "checkbox", id: "adopt-unlic" });
    const body = el("div", { className: "stack" }, [
      el("p", { text: "Adopt unmanaged skill '" + sk.name + "' into skills-lock.json and compute its pinned package hash." }),
      el("label", { className: "row-wrap small" }, [chk, el("span", { text: "Allow unlicensed (opt-in only if license is unknown; does not grant copyright permission)" })]),
    ]);
    openModal("Adopt Skill: " + sk.name, body, [
      el("button", { className: "btn", text: "Cancel", onClick: closeModal }),
      el("button", {
        className: "btn btn-primary",
        text: "Adopt Skill",
        onClick: async () => {
          closeModal();
          try {
            const res = await apiPost("/api/skills/adopt", { skill: sk.name, allow_unlicensed: chk.checked });
            showAlert("ok", "Adopted " + sk.name, { status: res.status, package_sha256: res.skill.package_sha256 });
            await refreshAll(true);
          } catch (err) { handleError("Adopt failed", err); }
        },
      }),
    ]);
  }

  function openUpdateModal(sk) {
    const refIn = el("input", { type: "text", placeholder: "Optional git ref / branch / tag / SHA", value: sk.ref || "" });
    const srcIn = el("input", { type: "text", placeholder: "Optional source override (empty = existing upstream)" });
    const body = el("div", { className: "stack" }, [
      el("div", { className: "small muted", text: "Current source: " + (sk.source || "unknown") + " · commit: " + (sk.commit || "local") }),
      el("label", { className: "stack small" }, ["Git Ref Override (optional)", refIn]),
      el("label", { className: "stack small" }, ["Source Override (optional)", srcIn]),
    ]);
    openModal("Update Skill: " + sk.name, body, [
      el("button", { className: "btn", text: "Cancel", onClick: closeModal }),
      el("button", {
        className: "btn btn-primary",
        text: "Run Atomic Update",
        onClick: async () => {
          closeModal();
          try {
            const res = await apiPost("/api/skills/update", {
              skill: sk.name,
              ref: refIn.value.trim() || null,
              source_override: srcIn.value.trim() || null,
            });
            showAlert("ok", "Updated " + sk.name + " atomically", { version: res.skill.version, commit: res.skill.commit, package_sha256: res.skill.package_sha256 });
            await refreshAll(true);
          } catch (err) { handleError("Update failed", err); }
        },
      }),
    ]);
  }

  function openRollbackModal(sk) {
    const revs = (sk.previous_revisions || []).slice().reverse();
    const sel = el("select");
    if (!revs.length) {
      sel.appendChild(el("option", { value: "", text: "(No backup revisions recorded)" }));
    } else {
      revs.forEach((r) => {
        sel.appendChild(el("option", { value: r.rev_id, text: r.rev_id + " · v" + (r.version || "?") + " · " + (r.backed_up_utc || "") }));
      });
    }
    const body = el("div", { className: "stack" }, [
      el("p", { className: "small", text: "Roll back '" + sk.name + "' to a verified backup snapshot. Any unverified/drifted active state is safely quarantined." }),
      sel,
    ]);
    openModal("Rollback Skill: " + sk.name, body, [
      el("button", { className: "btn", text: "Cancel", onClick: closeModal }),
      el("button", {
        className: "btn btn-primary",
        text: "Rollback",
        onClick: async () => {
          closeModal();
          try {
            const res = await apiPost("/api/skills/rollback", { skill: sk.name, rev_id: sel.value || null });
            showAlert("ok", "Rolled back " + sk.name, { restored_rev_id: res.restored_rev_id, quarantined_unverified_path: res.quarantined_unverified_path });
            await refreshAll(true);
          } catch (err) { handleError("Rollback failed", err); }
        },
      }),
    ]);
  }

  function openUninstallModal(sk) {
    const chk = el("input", { type: "checkbox" });
    const body = el("div", { className: "stack" }, [
      el("p", { text: "Uninstall managed skill '" + sk.name + "' from the Central Library. Required workflow skills and external skills are protected." }),
      el("label", { className: "row-wrap small" }, [chk, el("span", { text: "Keep backup snapshot in .agc-backups" })]),
    ]);
    openModal("Uninstall Skill: " + sk.name, body, [
      el("button", { className: "btn", text: "Cancel", onClick: closeModal }),
      el("button", {
        className: "btn btn-danger",
        text: "Confirm Uninstall",
        onClick: async () => {
          closeModal();
          try {
            const res = await apiPost("/api/skills/uninstall", { skill: sk.name, keep_backup: chk.checked });
            state.selectedSkill = null;
            showAlert("ok", "Uninstalled " + sk.name, res);
            await refreshAll(false);
          } catch (err) { handleError("Uninstall blocked", err); }
        },
      }),
    ]);
  }

  function renderSkills() {
    const root = document.getElementById("view-skills");
    clear(root);

    const overviewRoots = state.overview && state.overview.source_roots ? Object.keys(state.overview.source_roots) : [];
    const sourceRoots = Array.from(new Set(overviewRoots.concat(state.skills.map((s) => s.source_root)))).sort();
    const qInput = el("input", { type: "search", placeholder: "Search skills, tags, domains...", value: state.skillFilters.q });
    const ownSel = el("select", null, [
      el("option", { value: "", text: "All ownerships" }),
      el("option", { value: "managed", text: "managed" }),
      el("option", { value: "unmanaged_library", text: "unmanaged_library" }),
      el("option", { value: "external", text: "external" }),
    ]);
    ownSel.value = state.skillFilters.ownership;

    const rootSel = el("select", null, [el("option", { value: "", text: "All source roots" })].concat(
      sourceRoots.map((r) => el("option", { value: r, text: r }))
    ));
    rootSel.value = state.skillFilters.source_root;

    const sortSel = el("select", null, [
      el("option", { value: "name", text: "Sort: Name" }),
      el("option", { value: "ownership", text: "Sort: Ownership" }),
      el("option", { value: "version", text: "Sort: Version" }),
      el("option", { value: "updated", text: "Sort: Recently Updated" }),
    ]);
    sortSel.value = state.skillFilters.sort;

    const applyFilters = () => {
      state.skillFilters = { q: qInput.value, ownership: ownSel.value, source_root: rootSel.value, sort: sortSel.value };
      refreshAll(true);
    };
    qInput.addEventListener("keydown", (e) => { if (e.key === "Enter") applyFilters(); });
    ownSel.addEventListener("change", applyFilters);
    rootSel.addEventListener("change", applyFilters);
    sortSel.addEventListener("change", applyFilters);

    const toolbar = el("div", { className: "toolbar card" }, [
      qInput, ownSel, rootSel, sortSel,
      el("button", { className: "btn btn-primary btn-sm", text: "Apply", onClick: applyFilters }),
    ]);
    root.appendChild(toolbar);

    const split = el("div", { className: "split-detail" });
    const tblCard = el("div", { className: "card" }, [
      el("h2", { text: "Discoverable Central Skills (" + state.skills.length + ")" }),
      el("table", null, [
        el("thead", null, [el("tr", null, [
          el("th", { text: "Skill" }), el("th", { text: "Ownership" }), el("th", { text: "Integrity / Deps" }), el("th", { text: "Version" }), el("th", { text: "Source" }),
        ])]),
        el("tbody", null, state.skills.map((sk) => {
          const isSel = state.selectedSkill && state.selectedSkill.name === sk.name;
          const missingDeps = sk.missing_dependencies || [];
          return el("tr", {
            className: "clickable" + (isSel ? " selected" : ""),
            onClick: () => selectSkill(sk),
          }, [
            el("td", null, [
              el("strong", { text: sk.name }),
              el("div", { className: "small muted", text: (sk.description || "").slice(0, 96) }),
            ]),
            el("td", null, [ownershipPill(sk.ownership)]),
            el("td", null, [
              el("div", { className: "row-wrap" }, [
                pill(sk.integrity_ok ? "OK" : "DRIFTED", sk.integrity_ok ? "ok" : "err"),
                missingDeps.length ? pill("Missing deps: " + missingDeps.length, "warn") : null,
              ]),
            ]),
            el("td", null, [el("code", { text: sk.version || "unpinned" })]),
            el("td", null, [el("code", { text: sk.source_root })]),
          ]);
        })),
      ]),
    ]);
    split.appendChild(tblCard);

    const detailCard = el("div", { className: "card" });
    if (!state.selectedSkill) {
      detailCard.appendChild(el("h2", { text: "Skill Inspector" }));
      detailCard.appendChild(el("p", { className: "muted", text: "Select any skill row to inspect canonical path, dependencies, bundled files (SKILL.md, references, scripts, assets), and lifecycle controls." }));
    } else {
      const sk = state.selectedSkill;
      detailCard.appendChild(el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
        el("h2", { text: sk.name }),
        el("div", { className: "row-wrap" }, [ownershipPill(sk.ownership), pill(sk.integrity_ok ? "Integrity OK" : "DRIFTED", sk.integrity_ok ? "ok" : "err")]),
      ]));
      detailCard.appendChild(el("p", { className: "small", text: sk.description || "No description declared." }));

      const kv = el("div", { className: "kv-grid" }, [
        el("div", { className: "kv-key", text: "Canonical Path" }), el("code", { text: sk.path }),
        el("div", { className: "kv-key", text: "License" }), el("span", { text: sk.license || "Not declared / external" }),
        el("div", { className: "kv-key", text: "Commit / Rev" }), el("code", { text: sk.commit || "N/A" }),
        el("div", { className: "kv-key", text: "Requires" }), el("span", { text: (sk.requires && sk.requires.length) ? sk.requires.join(", ") : "None" }),
        el("div", { className: "kv-key", text: "Missing Deps" }), el("span", { text: (sk.missing_dependencies && sk.missing_dependencies.length) ? sk.missing_dependencies.join(", ") : "None" }),
        el("div", { className: "kv-key", text: "Package SHA256" }), el("code", { text: (sk.package_sha256 || "").slice(0, 24) + "..." }),
      ]);
      detailCard.appendChild(kv);

      const actions = el("div", { className: "row-wrap", style: "margin:12px 0;" });
      if (sk.ownership === "managed") {
        actions.appendChild(el("button", {
          className: "btn btn-sm",
          text: "Verify",
          onClick: async () => {
            try {
              const r = await apiPost("/api/skills/verify", { skill: sk.name });
              showAlert(r.exit_code === 0 ? "ok" : "warn", "Verify " + sk.name + ": " + r.status, r);
            } catch (err) { handleError("Verify failed", err); }
          },
        }));
        actions.appendChild(el("button", { className: "btn btn-sm btn-primary", text: "Update", onClick: () => openUpdateModal(sk) }));
        actions.appendChild(el("button", {
          className: "btn btn-sm",
          text: "Rollback (" + (sk.revision_count || 0) + ")",
          disabled: !(sk.revision_count > 0),
          onClick: () => openRollbackModal(sk),
        }));
        actions.appendChild(el("button", { className: "btn btn-sm btn-danger", text: "Uninstall", onClick: () => openUninstallModal(sk) }));
      } else if (sk.ownership === "unmanaged_library") {
        actions.appendChild(el("button", { className: "btn btn-sm btn-primary", text: "Adopt into Central Lock", onClick: () => openAdoptModal(sk) }));
      } else {
        actions.appendChild(el("div", { className: "banner banner-warn small", style: "margin:0;width:100%;", text: "External resource: read-only reference protected by EXTERNAL_RESOURCE_PROTECTED." }));
      }
      detailCard.appendChild(actions);

      detailCard.appendChild(el("h3", { text: "Bundled Package Files (" + state.skillFiles.length + ")" }));
      const chips = el("div", { className: "file-chips" }, state.skillFiles.map((f) => el("button", {
        className: "chip-btn" + (state.activeSkillFile === f.rel_path ? " active" : ""),
        text: f.rel_path,
        onClick: () => loadSkillFile(sk.name, f.rel_path),
      })));
      detailCard.appendChild(chips);
      if (state.activeSkillContent) {
        if (state.activeSkillContent.truncated) {
          detailCard.appendChild(el("div", { style: "margin:8px 0;" }, [pill("Truncated preview (first 256 KiB shown)", "warn")]));
        }
        detailCard.appendChild(el("pre", { text: state.activeSkillContent.content }));
      }
    }
    split.appendChild(detailCard);
    root.appendChild(split);
  }

  function renderDiscover() {
    const root = document.getElementById("view-discover");
    clear(root);

    root.appendChild(el("div", { className: "banner banner-info small" }, [
      el("strong", { text: "Explicit Source Discovery: " }),
      "Searches only the explicit GitHub owner/repo, Git URL, or local directory you specify (NOT a global internet index). Pre-install inspection never executes third-party scripts.",
    ]));

    const srcIn = el("input", { type: "text", placeholder: "owner/repo, https://..., or local dir", value: state.discoverSource, style: "min-width:280px;" });
    const qIn = el("input", { type: "text", placeholder: "Optional keyword filter", value: state.discoverQuery });
    const domIn = el("input", { type: "text", placeholder: "Optional domain", value: state.discoverDomain });
    const resultsHost = el("div");

    const renderResults = () => {
      clear(resultsHost);
      if (state.discoverResults) {
        const res = state.discoverResults;
        const card = el("div", { className: "card" }, [
          el("h2", { text: "Found " + res.count + " Skill(s) in " + res.source }),
          el("div", { className: "small muted", style: "margin-bottom:8px;", text: "Commit: " + (res.commit || "local directory") }),
          el("table", null, [
            el("thead", null, [el("tr", null, [el("th", { text: "Name" }), el("th", { text: "Version" }), el("th", { text: "License" }), el("th", { text: "Subpath" }), el("th", { text: "Action" })])]),
            el("tbody", null, (res.skills || []).map((sk) => el("tr", null, [
              el("td", null, [el("strong", { text: sk.name }), el("div", { className: "small muted", text: sk.description || "" })]),
              el("td", null, [el("code", { text: sk.version })]),
              el("td", null, [pill(sk.license + " (" + sk.license_class + ")", sk.license_class === "permissive" ? "ok" : sk.license_class === "restricted" ? "err" : "warn")]),
              el("td", null, [el("code", { text: sk.subpath })]),
              el("td", null, [el("button", {
                className: "btn btn-sm btn-primary",
                text: "Inspect",
                onClick: async () => {
                  const seq = ++state.inspectSeq;
                  const searchSrc = state.discoverSource;
                  const inspectedSrc = res.source;
                  state.inspectedSkill = null;
                  state.inspectedSourceInput = "";
                  renderResults();
                  try {
                    const inspected = await apiPost("/api/skills/inspect", {
                      source: inspectedSrc,
                      skill: sk.name,
                      subpath: sk.subpath,
                      ref: (sk.source_type === "git" && sk.commit) ? sk.commit : (res.commit || null),
                    });
                    if (seq !== state.inspectSeq || srcIn.value.trim() !== searchSrc) return;
                    state.inspectedSkill = inspected;
                    state.inspectedSourceInput = searchSrc;
                    renderResults();
                  } catch (err) {
                    if (seq !== state.inspectSeq) return;
                    handleError("Inspect failed", err);
                  }
                },
              })]),
            ]))),
          ]),
        ]);
        resultsHost.appendChild(card);
      }

      if (state.inspectedSkill && state.inspectedSkill.skill) {
        const sk = state.inspectedSkill.skill;
        const findings = sk.security_findings || [];
        const allowChk = el("input", { type: "checkbox" });
        const card = el("div", { className: "card" }, [
          el("h2", { text: "Pre-Install Inspection: " + sk.name }),
          el("div", { className: "kv-grid" }, [
            el("div", { className: "kv-key", text: "Source" }), el("code", { text: sk.source }),
            el("div", { className: "kv-key", text: "Commit / Subpath" }), el("code", { text: (sk.commit || "local") + " · " + sk.subpath }),
            el("div", { className: "kv-key", text: "Version" }), el("code", { text: sk.version }),
            el("div", { className: "kv-key", text: "License" }), el("span", { text: sk.license + " (" + sk.license_class + ", from " + sk.license_source + ")" }),
            el("div", { className: "kv-key", text: "Package SHA256" }), el("code", { text: sk.package_sha256 }),
            el("div", { className: "kv-key", text: "Files / Scripts" }), el("span", { text: sk.file_count + " file(s) · scripts: " + ((sk.script_files && sk.script_files.length) ? sk.script_files.join(", ") : "None") }),
            el("div", { className: "kv-key", text: "Security Scan" }),
            findings.length ? pill(findings.length + " finding(s): " + JSON.stringify(findings), "err") : pill("0 static risk findings", "ok"),
          ]),
        ]);
        if (sk.license_class === "unknown") {
          card.appendChild(el("label", { className: "row-wrap small", style: "margin:8px 0;" }, [
            allowChk,
            el("span", { text: "Explicit opt-in: install unknown-license skill (--allow-unlicensed; does NOT grant copyright permission)" }),
          ]));
        }
        card.appendChild(el("button", {
          className: "btn btn-primary",
          text: "Install Single Skill to Central Library",
          onClick: async () => {
            if (!state.inspectedSkill || state.inspectedSkill.skill !== sk || srcIn.value.trim() !== state.inspectedSourceInput) {
              state.inspectedSkill = null;
              state.inspectedSourceInput = "";
              renderResults();
              showAlert("warn", "Inspection state is stale; re-search and re-inspect before installing.");
              return;
            }
            const inspectedToken = state.inspectedSkill;
            try {
              const installed = await apiPost("/api/skills/install", {
                source: sk.source,
                skill: sk.name,
                subpath: sk.subpath,
                ref: null,
                expected_commit: sk.source_type === "git" ? (sk.commit || null) : null,
                expected_package_sha256: sk.package_sha256,
                expected_payload_sha256: sk.payload_sha256,
                expected_license_sha256: sk.license_sha256 || null,
                allow_unlicensed: allowChk.checked,
              });
              showAlert("ok", "Installed " + sk.name + " into Central Library", { commit: installed.skill.commit, package_sha256: installed.skill.package_sha256 });
              await refreshAll(false);
            } catch (err) {
              const reason = err && (err.reason || err.code);
              if (
                state.inspectedSkill === inspectedToken &&
                (reason === "INSPECTED_PACKAGE_MISMATCH" || reason === "INSPECTED_COMMIT_MISMATCH" || reason === "SOURCE_FETCH_FAILED")
              ) {
                state.inspectedSkill = null;
                state.inspectedSourceInput = "";
                renderResults();
              }
              handleError("Install blocked", err);
            }
          },
        }));
        resultsHost.appendChild(card);
      }
    };

    srcIn.addEventListener("input", () => {
      ++state.discoverSeq;
      ++state.inspectSeq;
      const hadInspected = Boolean(state.inspectedSkill);
      const hadResults = Boolean(state.discoverResults);
      if (hadInspected || hadResults) {
        state.discoverResults = null;
        state.inspectedSkill = null;
        state.inspectedSourceInput = "";
        renderResults();
        if (hadInspected) {
          showAlert("warn", "Source input changed; re-search and re-inspect before installing.");
        }
      }
    });

    const runSearch = async () => {
      const seq = ++state.discoverSeq;
      ++state.inspectSeq;
      state.discoverSource = srcIn.value.trim();
      state.discoverQuery = qIn.value.trim();
      state.discoverDomain = domIn.value.trim();
      state.discoverResults = null;
      state.inspectedSkill = null;
      state.inspectedSourceInput = "";
      renderResults();
      try {
        const res = await apiPost("/api/skills/search", {
          source: state.discoverSource,
          query: state.discoverQuery || null,
          domain: state.discoverDomain || null,
        });
        if (seq !== state.discoverSeq) return;
        state.discoverResults = res;
        renderResults();
      } catch (err) {
        if (seq !== state.discoverSeq) return;
        handleError("Source search failed", err);
      }
    };

    root.appendChild(el("div", { className: "toolbar card" }, [
      srcIn, qIn, domIn,
      el("button", { className: "btn btn-primary", text: "Search Source", onClick: runSearch }),
    ]));
    root.appendChild(resultsHost);
    renderResults();
  }

  async function selectWorkflow(name) {
    state.selectedWorkflow = name;
    try {
      state.workflowDoc = await apiGet("/api/workflows/" + encodeURIComponent(name) + "/doc");
      renderWorkflows();
    } catch (err) { handleError("Failed to read workflow doc", err); }
  }

  function renderWorkflowSvg(graph) {
    const nodes = graph.nodes || [];
    const edges = graph.edges || [];
    const wfNodes = nodes.filter((n) => n.node_type === "workflow");
    const skNodes = nodes.filter((n) => n.node_type === "skill");

    const width = 860;
    const height = Math.max(240, wfNodes.length * 86 + 32, skNodes.length * 52 + 40);
    const svg = svgEl("svg", { viewBox: "0 0 " + width + " " + height, width: "100%", height: String(height) });

    const pos = {};
    wfNodes.forEach((n, idx) => { pos[n.id] = { x: 24, y: 24 + idx * 86, w: 320, h: 42 }; });
    skNodes.forEach((n, idx) => { pos[n.id] = { x: 470, y: 24 + idx * 52, w: 340, h: 36 }; });

    edges.forEach((e) => {
      const a = pos[e.source];
      const b = pos[e.target];
      if (!a || !b) return;
      const active = !state.graphHighlight || state.graphHighlight === e.source || state.graphHighlight === e.target;
      const stroke = e.edge_type === "required" ? "#2557d6" : e.edge_type === "requires" ? "#9a5b00" : "#64748b";
      const dash = e.edge_type === "optional" ? "6,4" : e.edge_type === "requires" ? "3,3" : "";
      const pathD = e.source.startsWith("sk:") && e.target.startsWith("sk:")
        ? "M " + (a.x + a.w) + " " + (a.y + a.h / 2) + " C " + (a.x + a.w + 40) + " " + (a.y + a.h / 2) + ", " + (b.x + b.w + 40) + " " + (b.y + b.h / 2) + ", " + (b.x + b.w) + " " + (b.y + b.h / 2)
        : "M " + (a.x + a.w) + " " + (a.y + a.h / 2) + " C " + (a.x + a.w + 90) + " " + (a.y + a.h / 2) + ", " + (b.x - 90) + " " + (b.y + b.h / 2) + ", " + b.x + " " + (b.y + b.h / 2);
      const p = svgEl("path", {
        d: pathD,
        fill: "none",
        stroke,
        "stroke-width": active ? "2" : "1",
        "stroke-opacity": active ? "0.9" : "0.2",
      });
      if (dash) p.setAttribute("stroke-dasharray", dash);
      svg.appendChild(p);
    });

    nodes.forEach((n) => {
      const box = pos[n.id];
      if (!box) return;
      const isWf = n.node_type === "workflow";
      const isHi = state.graphHighlight === n.id;
      const fill = isWf ? "#e9f0ff" : n.ownership === "missing" ? "#fce8e6" : "#ffffff";
      const stroke = isHi ? "#2557d6" : isWf ? "#8eb0ff" : "#cbd5e1";
      const g = svgEl("g", { class: "graph-node" });
      g.addEventListener("click", () => {
        state.graphHighlight = state.graphHighlight === n.id ? null : n.id;
        renderWorkflows();
      });
      g.appendChild(svgEl("rect", { x: box.x, y: box.y, width: box.w, height: box.h, rx: 8, fill, stroke, "stroke-width": isHi ? 2.5 : 1.2 }));
      const label = svgEl("text", { x: box.x + 12, y: box.y + (isWf ? 25 : 22) });
      label.textContent = n.name + (isWf ? " [" + n.kind + "]" : " (" + (n.ownership || "?") + ")");
      g.appendChild(label);
      svg.appendChild(g);
    });
    return svg;
  }

  function renderWorkflows() {
    const root = document.getElementById("view-workflows");
    clear(root);
    const data = state.workflowsData;
    if (!data) return;

    root.appendChild(el("div", { className: "banner banner-info small" }, [
      el("strong", { text: "Read-Only Governance Visualization: " }),
      (data.graph && data.graph.note) + " Solid blue = required_skills; dashed gray = optional_skills; dotted amber = skill requires.",
    ]));

    const cards = el("div", { className: "grid-cards" }, (data.workflows || []).map((wf) => {
      const sel = state.selectedWorkflow === wf.name;
      return el("div", { className: "card", style: sel ? "border-color:var(--accent);" : "" }, [
        el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
          el("h2", { text: wf.name }),
          pill(wf.kind, "accent"),
        ]),
        el("div", { className: "kv-grid" }, [
          el("div", { className: "kv-key", text: "Work Classes" }), el("span", { text: (wf.work_classes || []).join(", ") }),
          el("div", { className: "kv-key", text: "Domains" }), el("span", { text: (wf.domains || []).join(", ") }),
          el("div", { className: "kv-key", text: "Required Skills" }), el("span", { text: (wf.required_skills || []).join(", ") || "None" }),
          el("div", { className: "kv-key", text: "Optional Skills" }), el("span", { text: (wf.optional_skills || []).join(", ") || "None" }),
          el("div", { className: "kv-key", text: "Source Root" }), el("code", { text: wf.source_root + ":" + wf.rel_path }),
        ]),
        el("button", { className: "btn btn-sm btn-primary", text: "Inspect Workflow SKILL.md", onClick: () => selectWorkflow(wf.name) }),
      ]);
    }));
    root.appendChild(cards);

    if (data.graph) {
      root.appendChild(el("div", { className: "card" }, [
        el("div", { className: "row-wrap", style: "justify-content:space-between;margin-bottom:8px;" }, [
          el("h2", { text: "Workflow -> Skill Dependency Graph (Click a node to highlight edges)" }),
          state.graphHighlight ? el("button", { className: "btn btn-sm", text: "Clear Highlight", onClick: () => { state.graphHighlight = null; renderWorkflows(); } }) : null,
        ]),
        el("div", { className: "svg-wrap" }, [renderWorkflowSvg(data.graph)]),
      ]));
    }

    if (state.workflowDoc) {
      root.appendChild(el("div", { className: "card" }, [
        el("h2", { text: "Workflow Document: " + state.workflowDoc.workflow }),
        el("div", { className: "small muted", text: state.workflowDoc.path + " · sha256: " + state.workflowDoc.sha256 }),
        state.workflowDoc.truncated ? el("div", { style: "margin:8px 0;" }, [pill("Truncated preview (first 256 KiB shown)", "warn")]) : null,
        el("pre", { text: state.workflowDoc.content }),
      ]));
    }
  }

  async function selectGovDoc(docId) {
    try {
      state.selectedGovDoc = await apiGet("/api/governance/doc?id=" + encodeURIComponent(docId));
      renderGovernance();
    } catch (err) { handleError("Failed to open document", err); }
  }

  function renderGovernance() {
    const root = document.getElementById("view-governance");
    clear(root);
    const data = state.governanceData;
    if (!data) return;

    root.appendChild(el("div", { className: "banner banner-info small", text: "Read-only allow-listed Governance File Browser & Studio Runtime Info. Editing native permissions or governance files is disabled by design." }));

    const split = el("div", { className: "split-detail" });
    const left = el("div", { className: "card" }, [
      el("h2", { text: "Governance Files & Manifests" }),
      el("table", null, [
        el("thead", null, [el("tr", null, [el("th", { text: "Document" }), el("th", { text: "Category" }), el("th", { text: "State / Git" }), el("th", { text: "Action" })])]),
        el("tbody", null, (data.documents || []).map((d) => el("tr", null, [
          el("td", null, [el("strong", { text: d.label }), el("div", { className: "small muted", text: d.path })]),
          el("td", null, [pill(d.category, "neutral")]),
          el("td", null, [
            el("div", { className: "row-wrap" }, [
              pill(d.state.kind, d.exists ? "ok" : "warn"),
              d.git ? pill((d.git.branch || "git") + "@" + (d.git.commit_short || "") + (d.git.dirty ? "*" : ""), "accent") : null,
            ]),
          ]),
          el("td", null, [el("button", { className: "btn btn-sm", text: "View", disabled: !d.exists, onClick: () => selectGovDoc(d.id) })]),
        ]))),
      ]),
    ]);
    split.appendChild(left);

    const right = el("div", { className: "card" });
    if (!state.selectedGovDoc) {
      right.appendChild(el("h2", { text: "Read-Only File & Diff Viewer" }));
      right.appendChild(el("p", { className: "muted", text: "Select any existing governance file on the left to inspect its contents, SHA-256, and uncommitted git diff (when applicable)." }));
    } else {
      const doc = state.selectedGovDoc;
      right.appendChild(el("h2", { text: doc.label }));
      right.appendChild(el("div", { className: "small muted", text: "Canonical: " + doc.canonical_path + " · sha256: " + (doc.sha256 || "N/A") }));
      if (doc.truncated) {
        right.appendChild(el("div", { style: "margin:8px 0;" }, [pill("Truncated preview (first 256 KiB shown)", "warn")]));
      }
      if (doc.git_diff) {
        right.appendChild(el("h3", { text: "Git Diff", style: "margin-top:10px;" }));
        right.appendChild(el("pre", { text: doc.git_diff }));
      }
      right.appendChild(el("pre", { text: doc.content }));
    }
    split.appendChild(right);
    root.appendChild(split);
  }

  function agentStatusTone(st) {
    if (st === "verified") return "ok";
    if (st === "deployed") return "accent";
    if (st === "not_configured") return "warn";
    return "neutral";
  }

  function renderAgents() {
    const root = document.getElementById("view-agents");
    clear(root);
    const data = state.agentsData;
    if (!data) return;

    root.appendChild(el("div", { className: "banner banner-info small", text: "Read-only Agent Integration Diagnostics. Native permissions, Sandbox configs, and Reviewer launch flags are strictly preserved and never mutated by AGC Studio." }));

    const cards = el("div", { className: "grid-cards" }, (data.agents || []).map((ag) => el("div", { className: "card" }, [
      el("div", { className: "row-wrap", style: "justify-content:space-between;margin-bottom:8px;" }, [
        el("h2", { text: ag.name }),
        pill(ag.status.toUpperCase(), agentStatusTone(ag.status)),
      ]),
      el("div", { className: "kv-grid" }, [
        el("div", { className: "kv-key", text: "Installed / Version" }), el("span", { text: ag.installed ? (ag.version || ag.binary_path) : "Not found on PATH" }),
        el("div", { className: "kv-key", text: ag.native_entry_label }), el("code", { text: ag.native_entry_path + " [" + ag.native_entry_state.kind + "]" }),
        el("div", { className: "kv-key", text: "Entry Source" }), el("code", { text: ag.entry_path_source || "default" }),
        el("div", { className: "kv-key", text: "AGC Entry Wired" }), pill(ag.agc_wired ? "Yes" : "No", ag.agc_wired ? "ok" : "warn"),
        el("div", { className: "kv-key", text: "Current Env Verification" }),
        (ag.current_env_verification && ag.current_env_verification.verified)
          ? pill("Verified", "ok")
          : pill("Unverified (" + ((ag.current_env_verification && ag.current_env_verification.reasons && ag.current_env_verification.reasons.length) ? ag.current_env_verification.reasons.join(", ") : "no_current_evidence") + ")", "warn"),
        el("div", { className: "kv-key", text: "CLI Path" }), el("code", { text: ag.cli_path + (ag.cli_exists ? " (exists)" : " (missing)") }),
        el("div", { className: "kv-key", text: "Integration Skill" }), el("code", { text: ag.integration_skill_path }),
        el("div", { className: "kv-key", text: "Central Library" }), el("code", { text: ag.central_library_path }),
      ]),
      el("h3", { text: "Historical Harness Evidence (Not Current-Env Proof)", style: "margin-top:10px;" }),
      el("ul", { className: "small" }, (ag.verified_capabilities || []).map((x) => el("li", { text: x }))),
      el("h3", { text: "Unverified / Pending" }),
      el("ul", { className: "small muted" }, (ag.unverified_capabilities || []).map((x) => el("li", { text: x }))),
      el("h3", { text: "Normal Agent vs. Read-Only Reviewer" }),
      el("div", { className: "small" }, [
        el("div", null, [el("strong", { text: "Normal: " }), ag.normal_vs_reviewer.normal_agent]),
        el("div", null, [el("strong", { text: "Reviewer: " }), ag.normal_vs_reviewer.reviewer]),
      ]),
      el("p", { className: "small muted", style: "margin-top:8px;border-top:1px solid var(--border);padding-top:8px;", text: ag.permission_guidance }),
    ])));
    root.appendChild(cards);
  }

  function renderHistory() {
    const root = document.getElementById("view-history");
    clear(root);
    const data = state.historyData;
    if (!data) return;

    if (state.lastVerifyResult) {
      const vr = state.lastVerifyResult;
      root.appendChild(el("div", { className: "card" }, [
        el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
          el("h2", { text: "Latest Integrity Verification Result" }),
          pill(vr.status + " (exit " + vr.exit_code + ")", vr.exit_code === 0 ? "ok" : "err"),
        ]),
        el("pre", { text: JSON.stringify(vr, null, 2) }),
      ]));
    }

    const histCard = el("div", { className: "card" }, [
      el("h2", { text: "Managed Skill Revision History (" + data.managed.length + ")" }),
    ]);
    if (!data.managed.length) {
      histCard.appendChild(el("p", { className: "muted", text: "No managed skills currently recorded in skills-lock.json." }));
    } else {
      data.managed.forEach((m) => {
        const block = el("div", { style: "border-top:1px solid var(--border);padding:10px 0;" }, [
          el("div", { className: "row-wrap", style: "justify-content:space-between;" }, [
            el("div", null, [el("strong", { text: m.name + " · v" + (m.version || "?") }), el("div", { className: "small muted", text: "Updated: " + (m.updated_utc || "N/A") + " · commit: " + (m.commit || "local") })]),
            pill((m.revisions || []).length + " backup(s)", "accent"),
          ]),
        ]);
        if (m.revisions && m.revisions.length) {
          block.appendChild(el("table", { style: "margin-top:8px;" }, [
            el("thead", null, [el("tr", null, [el("th", { text: "Revision ID" }), el("th", { text: "Version" }), el("th", { text: "Backed Up" }), el("th", { text: "Snapshot" }), el("th", { text: "Action" })])]),
            el("tbody", null, m.revisions.map((r) => el("tr", null, [
              el("td", null, [el("code", { text: r.rev_id })]),
              el("td", null, [el("code", { text: r.version || "?" })]),
              el("td", null, [el("span", { className: "small", text: r.backed_up_utc || "" })]),
              el("td", null, [pill(r.backup_exists ? "Verified Snapshot Present" : "Missing", r.backup_exists ? "ok" : "err")]),
              el("td", null, [el("button", {
                className: "btn btn-sm",
                text: "Rollback to Revision",
                disabled: !r.backup_exists,
                onClick: async () => {
                  try {
                    const out = await apiPost("/api/skills/rollback", { skill: m.name, rev_id: r.rev_id });
                    showAlert("ok", "Rolled back " + m.name + " to " + r.rev_id, out);
                    await ensureViewLoaded("history");
                  } catch (err) { handleError("Rollback failed", err); }
                },
              })]),
            ]))),
          ]));
        }
        histCard.appendChild(block);
      });
    }
    root.appendChild(histCard);

    const qCard = el("div", { className: "card" }, [
      el("h2", { text: "Quarantined Unverified Backups (" + data.quarantined.length + ")" }),
      el("p", { className: "small muted", text: "Drifted directories moved aside during rollback are strictly read-only diagnostics (verified: false) and cannot be promoted as rollback targets." }),
    ]);
    if (data.quarantined.length) {
      qCard.appendChild(el("table", null, [
        el("thead", null, [el("tr", null, [el("th", { text: "Skill" }), el("th", { text: "Quarantine Dir" }), el("th", { text: "Status" }), el("th", { text: "Path" })])]),
        el("tbody", null, data.quarantined.map((q) => el("tr", null, [
          el("td", null, [el("strong", { text: q.skill })]),
          el("td", null, [el("code", { text: q.dir_name })]),
          el("td", null, [pill("verified: false (non-promotable)", "warn")]),
          el("td", null, [el("code", { text: q.path })]),
        ]))),
      ]));
    }
    root.appendChild(qCard);
  }

  function init() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.getAttribute("data-view")));
    });
    document.getElementById("btn-refresh").addEventListener("click", () => ensureViewLoaded(state.view));
    document.getElementById("btn-verify-all").addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/skills/verify", {});
        state.lastVerifyResult = res;
        showAlert(res.exit_code === 0 ? "ok" : "warn", "Full Verify: " + res.status + " (exit " + res.exit_code + ")", {
          verified: (res.verified || []).length,
          drifted: (res.drifted || []).length,
          missing: (res.missing || []).length,
        });
        await ensureViewLoaded(state.view);
      } catch (err) { handleError("Verification failed", err); }
    });
    document.getElementById("modal-close").addEventListener("click", closeModal);
    document.getElementById("modal-backdrop").addEventListener("click", (e) => {
      if (e.target.id === "modal-backdrop") closeModal();
    });

    const initialHash = (window.location.hash || "").replace(/^#/, "");
    switchView(VIEW_TITLES[initialHash] ? initialHash : "overview");
  }

  document.addEventListener("DOMContentLoaded", init);
})();
