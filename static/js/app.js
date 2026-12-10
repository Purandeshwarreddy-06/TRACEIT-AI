/* TRACEIT AI - Vanilla JavaScript Controller (XSS-safe DOM creation) */

(function () {
  "use strict";

  const state = {
    activePage: "dashboard",
    reports: [],
    matches: [],
    notifications: [],
    dashboard: null,
    selectedMatchId: null,
    health: null,
  };

  const PAGE_META = {
    dashboard: [
      "Command Dashboard",
      "Real-time forensic overview across all active & sample cases",
    ],
    "detective-mode": [
      "Interactive Detective Mode",
      "Select any Lost & Found pair and click INVESTIGATE MATCH",
    ],
    "report-lost": [
      "Report Lost Item",
      "Register missing property with optional server-side private ownership clue",
    ],
    "report-found": [
      "Report Found Item",
      "Log discovered property for Gemini Vision Analyst indexing",
    ],
    "ai-detective": [
      "AI Detective Engine",
      "Multi-agent visual & contextual matching with transparent confidence scores",
    ],
    "evidence-report": [
      "Evidence Report",
      "Forensic breakdown of visual traits, similarities, date/location & summary",
    ],
    verification: [
      "Ownership Verification",
      "Private clue question challenge + mandatory human confirmation gate",
    ],
    notifications: [
      "Notifications Center",
      "Matches discovered, verification requests, and recovery status updates",
    ],
    "recovery-history": [
      "Recovery History",
      "End-to-end case tracking and chronological agent timelines",
    ],
  };

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      Object.entries(attrs).forEach(([k, v]) => {
        if (v === null || v === undefined) return;
        if (k === "class") {
          node.className = v;
        } else if (k === "text") {
          node.textContent = String(v);
        } else if (k.startsWith("on") && typeof v === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else {
          node.setAttribute(k, String(v));
        }
      });
    }
    if (children !== undefined && children !== null) {
      const list = Array.isArray(children) ? children : [children];
      list.forEach((child) => {
        if (child === null || child === undefined) return;
        if (typeof child === "string" || typeof child === "number") {
          node.appendChild(document.createTextNode(String(child)));
        } else {
          node.appendChild(child);
        }
      });
    }
    return node;
  }

  function clear(container) {
    while (container.firstChild) {
      container.removeChild(container.firstChild);
    }
  }

  function showToast(message, isError = false) {
    const box = document.getElementById("toast-container");
    const toast = el("div", { class: isError ? "toast error" : "toast", text: message });
    box.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, 4500);
  }

  async function apiFetch(url, options = {}) {
    const res = await fetch(url, options);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  function formatDateTime(iso) {
    if (!iso) return "N/A";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString();
  }

  function statusPill(status) {
    const map = {
      pending: ["PENDING", "pill-amber"],
      verification_requested: ["VERIFICATION REQUESTED", "pill-purple"],
      verified: ["HUMAN VERIFIED", "pill-blue"],
      recovered: ["RECOVERED", "pill-green"],
    };
    const [label, cls] = map[status] || [String(status || "OPEN").toUpperCase(), "pill-blue"];
    return el("span", { class: `pill ${cls}`, text: label });
  }

  function samplePill(isSample) {
    return isSample
      ? el("span", { class: "pill pill-amber", text: "SAMPLE DEMO" })
      : el("span", { class: "pill pill-green", text: "LIVE REPORT" });
  }

  function navigateTo(pageId, matchId) {
    state.activePage = pageId;
    if (matchId) {
      state.selectedMatchId = matchId;
    }

    document.querySelectorAll(".page").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `page-${pageId}`);
    });
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.page === pageId);
    });

    const [title, sub] = PAGE_META[pageId] || ["TRACEIT AI", ""];
    document.getElementById("page-heading").textContent = title;
    document.getElementById("page-subheading").textContent = sub;
    document.getElementById("sidebar").classList.remove("open");

    renderAll();
  }

  async function syncAll() {
    try {
      const [health, dashboard, reportsRes, matchesRes, notifsRes] = await Promise.all([
        apiFetch("/api/health"),
        apiFetch("/api/dashboard"),
        apiFetch("/api/reports"),
        apiFetch("/api/matches"),
        apiFetch("/api/notifications"),
      ]);
      state.health = health;
      state.dashboard = dashboard;
      state.reports = reportsRes.reports || [];
      state.matches = matchesRes.matches || [];
      state.notifications = notifsRes.notifications || [];
      if (!state.selectedMatchId && state.matches.length > 0) {
        state.selectedMatchId = state.matches[0].id;
      }
      renderAll();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderTelemetry() {
    if (!state.health) return;
    document.getElementById("sys-gemini-status").textContent = state.health.gemini_configured
      ? state.health.gemini_model
      : "Heuristic Fallback";
    document.getElementById("sys-db-status").textContent = state.health.db_backend;
    document.getElementById("sys-storage-status").textContent = state.health.storage_backend;
  }

  function renderDashboard() {
    if (!state.dashboard) return;
    const m = state.dashboard.metrics;
    document.getElementById("m-total-lost").textContent = m.total_lost;
    document.getElementById("m-total-found").textContent = m.total_found;
    document.getElementById("m-ai-matches").textContent = m.ai_matches;
    document.getElementById("m-ai-matches-sub").textContent =
      `${m.genuine_matches} live · ${m.sample_matches} sample`;
    document.getElementById("m-pending-ver").textContent = m.pending_verifications;
    document.getElementById("m-recovered").textContent = m.recovered_items;
    document.getElementById("nav-notif-count").textContent = m.unread_notifications;

    const actContainer = document.getElementById("dashboard-activity-list");
    clear(actContainer);
    const items = state.dashboard.recent_activity || [];
    if (!items.length) {
      actContainer.appendChild(el("p", { class: "muted", text: "No recent activity yet." }));
      return;
    }
    items.forEach((act) => {
      actContainer.appendChild(
        el("div", { class: "item-card" }, [
          el("div", { class: "item-card-top" }, [
            el("strong", { text: act.title }),
            samplePill(act.is_sample),
          ]),
          el("p", { class: "muted", text: act.message }),
          el("span", { class: "muted mono", text: formatDateTime(act.timestamp) }),
        ])
      );
    });
  }

  function renderScoreBreakdown(breakdown) {
    const rows = [
      ["Visual Similarity", breakdown.visual_similarity || 0, 35],
      ["Description Match", breakdown.description_similarity || 0, 30],
      ["Category Match", breakdown.category_match || 0, 15],
      ["Location Relevance", breakdown.location_relevance || 0, 10],
      ["Date / Time Fit", breakdown.temporal_relevance || 0, 10],
    ];
    return el(
      "div",
      { class: "breakdown-list" },
      rows.map(([label, val, max]) =>
        el("div", { class: "bar-row" }, [
          el("span", { text: label }),
          el("div", { class: "bar-track" }, [
            el("div", {
              class: "bar-fill",
              style: `width: ${Math.min(100, Math.round((val / max) * 100))}%`,
            }),
          ]),
          el("span", { class: "mono", text: `${val}/${max}` }),
        ])
      )
    );
  }

  function renderAiDetective() {
    const filter = document.getElementById("detective-filter").value;
    const container = document.getElementById("detective-matches-list");
    clear(container);

    const filtered = state.matches.filter((m) => {
      if (filter === "genuine") return !m.is_sample_match;
      if (filter === "sample") return m.is_sample_match;
      return true;
    });

    if (!filtered.length) {
      container.appendChild(
        el("p", { class: "muted", text: "No candidate matches for the selected filter." })
      );
    } else {
      filtered.forEach((m) => {
        const lost = m.lost_report || {};
        const found = m.found_report || {};
        container.appendChild(
          el("article", { class: "item-card" }, [
            el("div", { class: "item-card-top" }, [
              el("div", {}, [
                el("span", { class: "mono muted", text: m.case_code }),
                el("h4", {
                  text: `${lost.item_name || "Lost Item"} ↔ ${found.item_name || "Found Item"}`,
                }),
              ]),
              el("span", { class: "score-badge", text: `${m.confidence_score}%` }),
            ]),
            el("div", { class: "inline-controls" }, [
              samplePill(m.is_sample_match),
              statusPill(m.case_status),
              el("span", { class: "pill pill-blue", text: m.analysis_source || "ai" }),
            ]),
            renderScoreBreakdown(m.score_breakdown || {}),
            el("p", { class: "muted", text: m.investigation_summary }),
            el("div", { class: "inline-controls" }, [
              el(
                "button",
                {
                  class: "btn btn-sm btn-ghost",
                  onClick: () => navigateTo("evidence-report", m.id),
                },
                "Evidence Report"
              ),
              el(
                "button",
                {
                  class: "btn btn-sm btn-primary",
                  onClick: () => navigateTo("verification", m.id),
                },
                "Ownership Verification"
              ),
            ]),
          ])
        );
      });
    }

    const visionBox = document.getElementById("vision-reports-list");
    clear(visionBox);
    state.reports.forEach((r) => {
      const va = r.vision_analysis || {};
      const imgNode = r.image_filename
        ? el("img", {
            class: "evidence-photo",
            src: `/api/images/${encodeURIComponent(r.image_filename)}`,
            alt: r.item_name,
          })
        : null;

      visionBox.appendChild(
        el("article", { class: "item-card" }, [
          el("div", { class: "item-card-top" }, [
            el("div", {}, [
              el("span", { class: "mono muted", text: `${r.case_ref} · ${r.report_type.toUpperCase()}` }),
              el("h4", { text: r.item_name }),
            ]),
            samplePill(r.is_sample),
          ]),
          imgNode,
          el("p", { class: "muted", text: va.summary || r.description }),
          el("div", { class: "inline-controls" }, [
            el("span", { class: "pill pill-blue", text: r.category }),
            el("span", {
              class: "muted mono",
              text: `Colors: ${(va.colors || []).join(", ") || "unspecified"}`,
            }),
          ]),
        ])
      );
    });
  }

  function populateMatchSelectors() {
    const selectors = [
      document.getElementById("evidence-match-select"),
      document.getElementById("verification-match-select"),
    ];
    selectors.forEach((sel) => {
      clear(sel);
      if (!state.matches.length) {
        sel.appendChild(el("option", { value: "", text: "No matches available" }));
        return;
      }
      state.matches.forEach((m) => {
        const lostName = (m.lost_report && m.lost_report.item_name) || m.lost_report_id;
        const foundName = (m.found_report && m.found_report.item_name) || m.found_report_id;
        const prefix = m.is_sample_match ? "[SAMPLE] " : "";
        sel.appendChild(
          el("option", {
            value: m.id,
            text: `${prefix}${m.case_code} (${m.confidence_score}%): ${lostName} ↔ ${foundName}`,
          })
        );
      });
      if (state.selectedMatchId) {
        sel.value = state.selectedMatchId;
      }
    });
  }

  function renderReportDossierCard(title, report, showClueNotice) {
    if (!report) {
      return el("div", { class: "item-card", text: `${title}: Record unavailable` });
    }
    const va = report.vision_analysis || {};
    const children = [
      el("div", { class: "item-card-top" }, [
        el("h4", { text: `${title}: ${report.item_name}` }),
        el("span", { class: "mono pill pill-blue", text: report.case_ref }),
      ]),
    ];
    if (report.image_filename) {
      children.push(
        el("img", {
          class: "evidence-photo",
          src: `/api/images/${encodeURIComponent(report.image_filename)}`,
          alt: report.item_name,
        })
      );
    }
    children.push(
      el("p", { text: report.description }),
      el("p", { class: "muted", text: `Category: ${report.category} · Location: ${report.location}` }),
      el("p", { class: "muted", text: `Timestamp: ${formatDateTime(report.event_datetime)}` }),
      el("p", {
        class: "muted",
        text: `Vision Traits: ${(va.colors || []).join(", ")} | ${(va.distinctive_features || []).join(", ")}`,
      })
    );
    if (showClueNotice) {
      children.push(
        el("div", { class: "alert-box" }, [
          el("strong", { text: "Private Ownership Clue: " }),
          el("span", {
            text: report.has_private_clue
              ? "LOCKED SERVER-SIDE (Hidden from public & frontend)"
              : "None provided by reporter",
          }),
        ])
      );
    }
    return el("div", { class: "item-card" }, children);
  }

  function renderEvidenceReport() {
    const container = document.getElementById("evidence-detail-container");
    clear(container);
    const match = state.matches.find((m) => m.id === state.selectedMatchId) || state.matches[0];
    if (!match) {
      container.appendChild(
        el("p", { class: "muted", text: "Run AI Detective or Detective Mode to generate an evidence report." })
      );
      return;
    }

    container.appendChild(
      el("div", { class: "stack-list" }, [
        el("div", { class: "inline-controls" }, [
          samplePill(match.is_sample_match),
          statusPill(match.case_status),
          el("span", { class: "score-badge", text: `Confidence: ${match.confidence_score}%` }),
        ]),
        el("div", { class: "two-col-grid" }, [
          renderReportDossierCard("Lost Item", match.lost_report, true),
          renderReportDossierCard("Found Item", match.found_report, false),
        ]),
        el("div", { class: "item-card" }, [
          el("h4", { text: "Transparent Confidence Breakdown" }),
          renderScoreBreakdown(match.score_breakdown || {}),
        ]),
        el("div", { class: "two-col-grid" }, [
          el("div", { class: "item-card" }, [
            el("h4", { text: "Similar Visual Characteristics" }),
            el(
              "ul",
              { class: "bullet-list" },
              (match.visual_similarities || []).map((t) => el("li", { text: t }))
            ),
            el("h4", { text: "Description Similarities" }),
            el(
              "ul",
              { class: "bullet-list" },
              (match.description_similarities || []).map((t) => el("li", { text: t }))
            ),
          ]),
          el("div", { class: "item-card" }, [
            el("h4", { text: "Matching & Conflicting Evidence" }),
            el("p", { class: "muted", text: `Date & Location: ${match.date_location_relevance}` }),
            el(
              "ul",
              { class: "bullet-list" },
              (match.matching_evidence || []).map((t) => el("li", { text: `+ ${t}` }))
            ),
            el(
              "ul",
              { class: "bullet-list" },
              (match.conflicting_evidence || []).map((t) => el("li", { text: `! ${t}` }))
            ),
          ]),
        ]),
        el("div", { class: "alert-box" }, [
          el("strong", { text: "AI Investigation Summary: " }),
          el("span", { text: match.investigation_summary }),
          el("br"),
          el("strong", { text: "Recommended Next Step: " }),
          el("span", { text: match.recommended_next_step }),
        ]),
        el("div", { class: "inline-controls" }, [
          el(
            "button",
            {
              class: "btn btn-primary",
              onClick: () => navigateTo("verification", match.id),
            },
            "Proceed to Ownership Verification"
          ),
        ]),
      ])
    );
  }

  function renderVerificationWorkspace() {
    const box = document.getElementById("verification-workspace");
    clear(box);
    const match = state.matches.find((m) => m.id === state.selectedMatchId) || state.matches[0];
    if (!match) {
      box.appendChild(el("p", { class: "muted", text: "No match selected." }));
      return;
    }

    const ver = match.verification;
    box.appendChild(
      el("div", { class: "alert-box" }, [
        el("strong", { text: "Zero-Leak Verification Policy: " }),
        el("span", {
          text: "Private ownership clues remain strictly server-side. AI never certifies ownership alone; human confirmation is mandatory before recovery.",
        }),
      ])
    );

    box.appendChild(
      el("div", { class: "inline-controls" }, [
        el("span", { class: "mono", text: match.case_code }),
        samplePill(match.is_sample_match),
        statusPill(match.case_status),
      ])
    );

    if (!ver) {
      box.appendChild(
        el("div", { class: "item-card" }, [
          el("p", {
            text: "Generate private verification questions tailored to the lost item's hidden clue without exposing the clue.",
          }),
          el(
            "button",
            {
              class: "btn btn-primary",
              onClick: async () => {
                try {
                  await apiFetch("/api/verifications/request", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ match_id: match.id }),
                  });
                  showToast("Verification questions generated.");
                  await syncAll();
                } catch (err) {
                  showToast(err.message, true);
                }
              },
            },
            "Generate Private Verification Questions"
          ),
        ])
      );
      return;
    }

    // Question & Answer form
    const answerInputs = [];
    const formEl = el("form", {
      class: "detective-form item-card",
      onSubmit: async (e) => {
        e.preventDefault();
        try {
          const answers = answerInputs.map(({ id, input }) => ({
            id,
            answer: input.value.trim(),
          }));
          await apiFetch(`/api/verifications/${encodeURIComponent(match.id)}/submit`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ answers }),
          });
          showToast("Answers evaluated by Verification Agent. Awaiting human confirmation.");
          await syncAll();
        } catch (err) {
          showToast(err.message, true);
        }
      },
    });

    formEl.appendChild(el("h4", { text: "Private Ownership Questions" }));
    (ver.questions || []).forEach((q, idx) => {
      const existing = (ver.submitted_answers || []).find((a) => a.id === q.id);
      const inp = el("textarea", {
        rows: "2",
        maxlength: "600",
        required: "required",
        placeholder: "Enter claimant's answer...",
      });
      if (existing) inp.value = existing.answer;
      if (match.case_status === "verified" || match.case_status === "recovered") {
        inp.disabled = true;
      }
      answerInputs.push({ id: q.id, input: inp });
      formEl.appendChild(
        el("div", { class: "field" }, [
          el("label", { text: `Q${idx + 1}: ${q.question}` }),
          inp,
        ])
      );
    });

    if (match.case_status === "pending" || match.case_status === "verification_requested") {
      formEl.appendChild(
        el("button", { type: "submit", class: "btn btn-primary" }, "Submit Answers for AI Advisory Check")
      );
    }
    box.appendChild(formEl);

    if (ver.ai_assessment) {
      const a = ver.ai_assessment;
      box.appendChild(
        el("div", { class: "item-card" }, [
          el("div", { class: "item-card-top" }, [
            el("h4", { text: "Verification Agent Advisory Assessment" }),
            el("span", {
              class: `pill ${a.assessment === "passed" ? "pill-green" : a.assessment === "needs_review" ? "pill-amber" : "pill-red"}`,
              text: `${a.assessment.toUpperCase()} (${a.confidence}%)`,
            }),
          ]),
          el("p", { text: a.reasoning }),
          el(
            "ul",
            { class: "bullet-list" },
            (a.matched_points || []).map((p) => el("li", { text: `+ ${p}` }))
          ),
          el(
            "ul",
            { class: "bullet-list" },
            (a.discrepancies || []).map((d) => el("li", { text: `! ${d}` }))
          ),
        ])
      );
    }

    // Human Confirmation & Recovery Gate
    if (ver.status === "answers_submitted" && match.case_status === "verification_requested") {
      const noteInput = el("input", {
        type: "text",
        maxlength: "300",
        placeholder: "Coordinator confirmation note (e.g., checked physical ID / hidden item)...",
      });
      box.appendChild(
        el("div", { class: "item-card" }, [
          el("h4", { text: "Step 2: Mandatory Human Confirmation" }),
          el("p", {
            class: "muted",
            text: "AI assessment is advisory only. A human coordinator must explicitly confirm ownership.",
          }),
          el("div", { class: "field" }, [noteInput]),
          el("div", { class: "inline-controls" }, [
            el(
              "button",
              {
                class: "btn btn-success",
                onClick: async () => {
                  try {
                    await apiFetch(`/api/verifications/${encodeURIComponent(match.id)}/confirm`, {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ reviewer_note: noteInput.value.trim() }),
                    });
                    showToast("Ownership confirmed by human coordinator!");
                    await syncAll();
                  } catch (err) {
                    showToast(err.message, true);
                  }
                },
              },
              "Confirm Ownership (Human Verification)"
            ),
            el(
              "button",
              {
                class: "btn btn-ghost",
                onClick: async () => {
                  try {
                    await apiFetch(`/api/verifications/${encodeURIComponent(match.id)}/reject`, {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ reviewer_note: noteInput.value.trim() }),
                    });
                    showToast("Claim rejected and case reopened.");
                    await syncAll();
                  } catch (err) {
                    showToast(err.message, true);
                  }
                },
              },
              "Reject Claim (Reopen Case)"
            ),
          ]),
        ])
      );
    }

    if (match.case_status === "verified") {
      const handoffInput = el("input", {
        type: "text",
        maxlength: "300",
        placeholder: "Handoff details (e.g., returned at Security Desk)...",
      });
      box.appendChild(
        el("div", { class: "item-card" }, [
          el("h4", { text: "Step 3: Complete Item Recovery" }),
          el("div", { class: "field" }, [handoffInput]),
          el(
            "button",
            {
              class: "btn btn-success",
              onClick: async () => {
                try {
                  await apiFetch(`/api/recovery/${encodeURIComponent(match.id)}/complete`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ handoff_note: handoffInput.value.trim() }),
                  });
                  showToast("Case marked as RECOVERED!");
                  await syncAll();
                } catch (err) {
                  showToast(err.message, true);
                }
              },
            },
            "Mark Item as Recovered"
          ),
        ])
      );
    }
  }

  function renderNotifications() {
    const filter = document.getElementById("notif-filter").value;
    const container = document.getElementById("notifications-list");
    clear(container);

    const items = state.notifications.filter((n) => filter === "all" || n.event_type === filter);
    if (!items.length) {
      container.appendChild(el("p", { class: "muted", text: "No notifications match this filter." }));
      return;
    }

    items.forEach((n) => {
      container.appendChild(
        el("div", { class: "item-card" }, [
          el("div", { class: "item-card-top" }, [
            el("div", {}, [
              el("strong", { text: n.title }),
              el("p", { class: "muted", text: n.message }),
            ]),
            el("div", { class: "inline-controls" }, [
              samplePill(n.is_sample),
              el("span", {
                class: `pill ${n.read ? "pill-blue" : "pill-purple"}`,
                text: n.read ? "READ" : "NEW",
              }),
            ]),
          ]),
          el("div", { class: "inline-controls" }, [
            el("span", { class: "muted mono", text: formatDateTime(n.created_at) }),
            n.match_id
              ? el(
                  "button",
                  {
                    class: "btn btn-sm btn-ghost",
                    onClick: () => navigateTo("evidence-report", n.match_id),
                  },
                  "Open Case"
                )
              : null,
            !n.read
              ? el(
                  "button",
                  {
                    class: "btn btn-sm btn-primary",
                    onClick: async () => {
                      try {
                        await apiFetch(`/api/notifications/${encodeURIComponent(n.id)}/read`, {
                          method: "POST",
                        });
                        await syncAll();
                      } catch (err) {
                        showToast(err.message, true);
                      }
                    },
                  },
                  "Mark Read"
                )
              : null,
          ]),
        ])
      );
    });
  }

  function renderRecoveryHistory() {
    const filter = document.getElementById("recovery-status-filter").value;
    const container = document.getElementById("recovery-history-list");
    clear(container);

    const items = state.matches.filter((m) => filter === "all" || m.case_status === filter);
    if (!items.length) {
      container.appendChild(el("p", { class: "muted", text: "No cases for this status." }));
      return;
    }

    items.forEach((m) => {
      const lost = m.lost_report || {};
      const found = m.found_report || {};
      const timelineEl = el(
        "div",
        { class: "timeline" },
        (m.timeline || []).map((t) =>
          el("div", { class: "timeline-item" }, [
            el("strong", { text: t.event }),
            el("div", { class: "muted", text: `${t.actor} · ${formatDateTime(t.timestamp)}` }),
            el("div", { class: "muted", text: t.details }),
          ])
        )
      );

      container.appendChild(
        el("article", { class: "item-card" }, [
          el("div", { class: "item-card-top" }, [
            el("div", {}, [
              el("span", { class: "mono muted", text: `${m.case_code} · Confidence ${m.confidence_score}%` }),
              el("h4", { text: `${lost.item_name || "Lost"} ↔ ${found.item_name || "Found"}` }),
            ]),
            el("div", { class: "inline-controls" }, [
              samplePill(m.is_sample_match),
              statusPill(m.case_status),
            ]),
          ]),
          timelineEl,
          el("div", { class: "inline-controls" }, [
            el(
              "button",
              {
                class: "btn btn-sm btn-ghost",
                onClick: () => navigateTo("evidence-report", m.id),
              },
              "Evidence Report"
            ),
            el(
              "button",
              {
                class: "btn btn-sm btn-primary",
                onClick: () => navigateTo("verification", m.id),
              },
              "Manage Verification / Recovery"
            ),
          ]),
        ])
      );
    });
  }

  function renderDetectiveMode() {
    const lostSel = document.getElementById("dm-lost-select");
    const foundSel = document.getElementById("dm-found-select");
    const prevLost = lostSel.value;
    const prevFound = foundSel.value;

    const lostReports = state.reports.filter((r) => r.report_type === "lost");
    const foundReports = state.reports.filter((r) => r.report_type === "found");

    clear(lostSel);
    lostReports.forEach((r) => {
      const tag = r.is_sample ? "[SAMPLE] " : "";
      lostSel.appendChild(el("option", { value: r.id, text: `${tag}${r.case_ref}: ${r.item_name}` }));
    });
    if (prevLost && lostReports.some((r) => r.id === prevLost)) lostSel.value = prevLost;

    clear(foundSel);
    foundReports.forEach((r) => {
      const tag = r.is_sample ? "[SAMPLE] " : "";
      foundSel.appendChild(el("option", { value: r.id, text: `${tag}${r.case_ref}: ${r.item_name}` }));
    });
    if (prevFound && foundReports.some((r) => r.id === prevFound)) foundSel.value = prevFound;

    updateDetectiveModePreviews();
  }

  function updateDetectiveModePreviews() {
    const lostId = document.getElementById("dm-lost-select").value;
    const foundId = document.getElementById("dm-found-select").value;
    const lost = state.reports.find((r) => r.id === lostId);
    const found = state.reports.find((r) => r.id === foundId);

    const renderMini = (boxId, rep) => {
      const box = document.getElementById(boxId);
      clear(box);
      if (!rep) {
        box.appendChild(el("span", { text: "No report selected." }));
        return;
      }
      if (rep.image_filename) {
        box.appendChild(
          el("img", {
            src: `/api/images/${encodeURIComponent(rep.image_filename)}`,
            alt: rep.item_name,
          })
        );
      }
      box.appendChild(samplePill(rep.is_sample));
      box.appendChild(el("strong", { text: `${rep.category} · ${rep.location}` }));
      box.appendChild(el("span", { text: rep.description }));
    };

    renderMini("dm-lost-preview", lost);
    renderMini("dm-found-preview", found);
    const invBtn = document.getElementById("btn-investigate-match");
    if (invBtn) {
      invBtn.disabled = !(lost && found);
    }
  }

  function renderInvestigationResult(match) {
    const panel = document.getElementById("dm-result-panel");
    clear(panel);
    if (!match) return;

    panel.appendChild(
      el("div", { class: "item-card" }, [
        el("div", { class: "item-card-top" }, [
          el("div", {}, [
            el("span", { class: "mono muted", text: `INVESTIGATION COMPLETE · ${match.case_code}` }),
            el("h4", { text: "6-Point Forensic Match Analysis" }),
          ]),
          el("span", { class: "score-badge", text: `${match.confidence_score}%` }),
        ]),
        el("div", { class: "inline-controls" }, [
          samplePill(match.is_sample_match),
          el("span", { class: "pill pill-blue", text: match.analysis_source || "ai" }),
        ]),
        renderScoreBreakdown(match.score_breakdown || {}),
        el("div", { class: "two-col-grid" }, [
          el("div", {}, [
            el("h4", { text: "Identified Similarities" }),
            el(
              "ul",
              { class: "bullet-list" },
              [...(match.visual_similarities || []), ...(match.matching_evidence || [])].map((s) =>
                el("li", { text: s })
              )
            ),
          ]),
          el("div", {}, [
            el("h4", { text: "Differences & Conflicting Evidence" }),
            el(
              "ul",
              { class: "bullet-list" },
              (match.conflicting_evidence || []).map((c) => el("li", { text: c }))
            ),
          ]),
        ]),
        el("div", { class: "alert-box" }, [
          el("strong", { text: "Evidence Explanation: " }),
          el("span", { text: match.investigation_summary }),
          el("br"),
          el("strong", { text: "Recommended Next Verification Step: " }),
          el("span", { text: match.recommended_next_step }),
        ]),
        el("div", { class: "inline-controls" }, [
          el(
            "button",
            {
              class: "btn btn-ghost",
              onClick: () => navigateTo("evidence-report", match.id),
            },
            "Open Full Evidence Report"
          ),
          el(
            "button",
            {
              class: "btn btn-primary",
              onClick: () => navigateTo("verification", match.id),
            },
            "Start Ownership Verification"
          ),
        ]),
      ])
    );
  }

  function renderAll() {
    renderTelemetry();
    renderDashboard();
    populateMatchSelectors();
    renderAiDetective();
    renderEvidenceReport();
    renderVerificationWorkspace();
    renderNotifications();
    renderRecoveryHistory();
    renderDetectiveMode();
  }

  function setupPhotoPreview(inputId, previewId) {
    const input = document.getElementById(inputId);
    const preview = document.getElementById(previewId);
    input.addEventListener("change", () => {
      clear(preview);
      const file = input.files && input.files[0];
      if (!file) return;
      if (file.size > 1024 * 1024) {
        showToast("Image exceeds the 1 MB maximum size limit.", true);
        input.value = "";
        return;
      }
      const allowed = ["image/jpeg", "image/png", "image/webp", "image/gif"];
      if (!allowed.includes(file.type)) {
        showToast("Only JPEG, PNG, WEBP, and GIF images are allowed.", true);
        input.value = "";
        return;
      }
      const url = URL.createObjectURL(file);
      preview.appendChild(el("img", { src: url, alt: "Preview" }));
    });
  }

  function localDateTimeNow() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function setupReportForm(formId, reportType) {
    const form = document.getElementById(formId);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = form.querySelector("button[type='submit']");
      btn.disabled = true;
      try {
        const fd = new FormData(form);
        fd.append("report_type", reportType);
        const res = await apiFetch("/api/reports", { method: "POST", body: fd });
        form.reset();
        const dtInput = form.querySelector("input[type='datetime-local']");
        if (dtInput) dtInput.value = localDateTimeNow();
        const preview = form.querySelector(".photo-preview");
        if (preview) clear(preview);
        showToast(`${reportType.toUpperCase()} report logged (${res.report.case_ref})!`);
        await syncAll();
        navigateTo("ai-detective");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
      }
    });
  }

  function init() {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => navigateTo(btn.dataset.page));
    });
    document.querySelectorAll("[data-jump]").forEach((btn) => {
      btn.addEventListener("click", () => navigateTo(btn.dataset.jump));
    });
    document.getElementById("mobile-menu-btn").addEventListener("click", () => {
      document.getElementById("sidebar").classList.toggle("open");
    });
    document.getElementById("btn-refresh-all").addEventListener("click", syncAll);

    document.getElementById("detective-filter").addEventListener("change", renderAiDetective);
    document.getElementById("notif-filter").addEventListener("change", renderNotifications);
    document.getElementById("recovery-status-filter").addEventListener("change", renderRecoveryHistory);

    document.getElementById("evidence-match-select").addEventListener("change", (e) => {
      state.selectedMatchId = e.target.value;
      renderEvidenceReport();
    });
    document.getElementById("verification-match-select").addEventListener("change", (e) => {
      state.selectedMatchId = e.target.value;
      renderVerificationWorkspace();
    });

    document.getElementById("dm-lost-select").addEventListener("change", updateDetectiveModePreviews);
    document.getElementById("dm-found-select").addEventListener("change", updateDetectiveModePreviews);

    document.getElementById("btn-run-detective").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/detective/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ include_samples: true }),
        });
        showToast(`AI Detective evaluated ${res.pairs_evaluated} pair(s).`);
        await syncAll();
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("btn-investigate-match").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const reportA = document.getElementById("dm-lost-select").value;
      const reportB = document.getElementById("dm-found-select").value;
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/detective/investigate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ report_a_id: reportA, report_b_id: reportB }),
        });
        state.selectedMatchId = res.match.id;
        showToast(`Investigation complete: ${res.match.confidence_score}% match confidence.`);
        await syncAll();
        renderInvestigationResult(res.match);
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
      }
    });

    setupPhotoPreview("lost-photo", "lost-photo-preview");
    setupPhotoPreview("found-photo", "found-photo-preview");
    setupReportForm("form-report-lost", "lost");
    setupReportForm("form-report-found", "found");

    // Set sensible local datetime default values for forms
    const nowLocal = localDateTimeNow();
    document.getElementById("lost-datetime").value = nowLocal;
    document.getElementById("found-datetime").value = nowLocal;

    syncAll();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
