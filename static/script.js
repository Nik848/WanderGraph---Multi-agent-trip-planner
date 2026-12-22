
(() => {
    "use strict";

    // ============================================================
    // CONFIGURATION
    // ============================================================

    const API_ENDPOINT = "/api/travel";
    const APPROVAL_ENDPOINT = "/api/travel/approve";
    const HEALTH_ENDPOINT = "/health";

    const STORAGE_THREAD_KEY = "travel_thread_id";
    const STORAGE_TURNS_KEY = "travel_turns_v2";
    const MAX_STORED_TURNS = 10;

    const AGENT_INFO = {
        flight_agent: {
            name: "Flight Agent",
            description: "Flight routes, airlines and airfare guidance",
            icon: "✈"
        },
        hotel_agent: {
            name: "Hotel Agent",
            description: "Accommodation and hotel recommendations",
            icon: "⌂"
        },
        weather_agent: {
            name: "Weather Agent",
            description: "Weather conditions and forecast guidance",
            icon: "☁"
        },
        budget_agent: {
            name: "Budget Agent",
            description: "Cost analysis and budget feasibility",
            icon: "₹"
        },
        itinerary_agent: {
            name: "Itinerary Agent",
            description: "Combines research into a complete travel plan",
            icon: "▤"
        }
    };

    // ============================================================
    // STATE
    // ============================================================

    let currentThreadId =
        localStorage.getItem(STORAGE_THREAD_KEY) || null;

    let turns = loadStoredTurns();

    let activeTurnIndex =
        turns.length > 0 ? turns.length - 1 : -1;

    let activeTab = "overview";
    let activeController = null;
    let lastFailedMessage = "";

    let elapsedTimer = null;
    let stageTimer = null;
    let toastTimer = null;

    // ============================================================
    // DOM ELEMENTS
    // ============================================================

    const el = {
        header: document.getElementById("siteHeader"),
        statusIndicator: document.getElementById("statusIndicator"),
        statusLabel: document.getElementById("statusLabel"),

        newTripBtn: document.getElementById("newTripBtn"),
        userInput: document.getElementById("userInput"),
        sessionChip: document.getElementById("sessionChip"),

        shortcutHint: document.getElementById("shortcutHint"),
        sendBtn: document.getElementById("sendBtn"),
        btnText: document.getElementById("btnText"),
        btnArrow: document.getElementById("btnArrow"),
        btnLoader: document.getElementById("btnLoader"),
        cancelBtn: document.getElementById("cancelBtn"),

        suggestions: document.getElementById("suggestions"),

        errorBox: document.getElementById("errorBox"),
        errorMessage: document.getElementById("errorMessage"),
        retryBtn: document.getElementById("retryBtn"),
        dismissErrorBtn: document.getElementById("dismissErrorBtn"),

        loadingSection: document.getElementById("loadingSection"),
        loadingTitle: document.getElementById("loadingTitle"),
        loadingDescription: document.getElementById("loadingDescription"),
        loadingElapsed: document.getElementById("loadingElapsed"),
        progressSteps: document.getElementById("progressSteps"),

        historySection: document.getElementById("historySection"),
        historyList: document.getElementById("historyList"),

        resultSection: document.getElementById("resultSection"),

        threadCopyBtn: document.getElementById("threadCopyBtn"),
        threadInfo: document.getElementById("threadInfo"),

        callsDivider: document.getElementById("callsDivider"),
        callsInfo: document.getElementById("callsInfo"),

        revisionDivider: document.getElementById("revisionDivider"),
        revisionInfo: document.getElementById("revisionInfo"),

        exportBar: document.getElementById("exportBar"),
        copyBtn: document.getElementById("copyBtn"),
        copyBtnText: document.getElementById("copyBtnText"),

        downloadBtn: document.getElementById("downloadBtn"),
        downloadBtnText: document.getElementById("downloadBtnText"),

        activeQueryWrap: document.getElementById("activeQueryWrap"),
        activeQueryText: document.getElementById("activeQueryText"),

        resultTabs: document.getElementById("resultTabs"),
        pdfContent: document.getElementById("pdfContent"),
        pdfDate: document.getElementById("pdfDate"),

        resultBox: document.getElementById("resultBox"),
        refineBtn: document.getElementById("refineBtn"),

        toast: document.getElementById("toast")
    };

    // ============================================================
    // INITIAL CONFIGURATION
    // ============================================================

    if (typeof marked !== "undefined" &&
        typeof marked.setOptions === "function") {

        marked.setOptions({
            gfm: true,
            breaks: true
        });
    }

    // ============================================================
    // STORAGE
    // ============================================================

    function loadStoredTurns() {
        try {
            const raw = localStorage.getItem(STORAGE_TURNS_KEY);

            if (!raw) return [];

            const parsed = JSON.parse(raw);

            return Array.isArray(parsed) ? parsed : [];

        } catch {
            return [];
        }
    }

    function saveStoredTurns() {
        try {
            localStorage.setItem(
                STORAGE_TURNS_KEY,
                JSON.stringify(turns.slice(-MAX_STORED_TURNS))
            );
        } catch {
            console.warn("Could not persist travel history.");
        }
    }

    function persistThreadId() {
        if (currentThreadId) {
            localStorage.setItem(
                STORAGE_THREAD_KEY,
                currentThreadId
            );
        } else {
            localStorage.removeItem(STORAGE_THREAD_KEY);
        }
    }

    // ============================================================
    // GENERAL HELPERS
    // ============================================================

    function getActiveTurn() {
        if (
            activeTurnIndex < 0 ||
            activeTurnIndex >= turns.length
        ) {
            return null;
        }

        return turns[activeTurnIndex];
    }

    function formatShortId(id) {
        if (!id) return "";

        const clean = String(id).replace(/^user_/, "");

        return clean.length > 10
            ? `#${clean.slice(0, 8)}`
            : `#${clean}`;
    }

    function escapeHtml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function formatRawContent(content) {
        if (content === null || content === undefined) {
            return "";
        }

        if (typeof content === "string") {
            const trimmed = content.trim();

            if (!trimmed) return "";

            if (
                (trimmed.startsWith("{") && trimmed.endsWith("}")) ||
                (trimmed.startsWith("[") && trimmed.endsWith("]"))
            ) {
                try {
                    return "```json\n" +
                        JSON.stringify(JSON.parse(trimmed), null, 2) +
                        "\n```";
                } catch {
                    return trimmed;
                }
            }

            return trimmed;
        }

        try {
            return "```json\n" +
                JSON.stringify(content, null, 2) +
                "\n```";
        } catch {
            return String(content);
        }
    }

    function renderMarkdownSafe(markdown) {
        const content = formatRawContent(markdown);

        if (!content) {
            return '<p class="empty-content">No information available.</p>';
        }

        if (typeof marked === "undefined") {
            return `<pre>${escapeHtml(content)}</pre>`;
        }

        const rawHtml = marked.parse(content);

        if (typeof DOMPurify !== "undefined") {
            return DOMPurify.sanitize(rawHtml, {
                USE_PROFILES: { html: true },
                ADD_ATTR: ["target", "rel"]
            });
        }

        const template = document.createElement("template");

        template.innerHTML = rawHtml;

        template.content
            .querySelectorAll(
                "script, iframe, object, embed, style, link, meta"
            )
            .forEach(node => node.remove());

        template.content.querySelectorAll("*").forEach(node => {
            [...node.attributes].forEach(attr => {
                const name = attr.name.toLowerCase();
                const value = attr.value.trim().toLowerCase();

                if (
                    name.startsWith("on") ||
                    (
                        ["href", "src"].includes(name) &&
                        value.startsWith("javascript:")
                    )
                ) {
                    node.removeAttribute(attr.name);
                }
            });
        });

        return template.innerHTML;
    }

    function showToast(message) {
        if (!el.toast) return;

        el.toast.textContent = message;
        el.toast.classList.remove("hidden");

        clearTimeout(toastTimer);

        toastTimer = setTimeout(() => {
            el.toast.classList.add("hidden");
        }, 2200);
    }

    function showError(message, canRetry = false) {
        if (!el.errorBox || !el.errorMessage) {
            alert(message);
            return;
        }

        el.errorMessage.textContent = message;

        if (el.retryBtn) {
            el.retryBtn.classList.toggle("hidden", !canRetry);
        }

        el.errorBox.classList.remove("hidden");
    }

    function hideError() {
        if (!el.errorBox) return;

        el.errorBox.classList.add("hidden");

        if (el.errorMessage) {
            el.errorMessage.textContent = "";
        }
    }

    function autoResizeTextarea() {
        if (!el.userInput) return;

        el.userInput.style.height = "auto";

        const height = Math.min(
            Math.max(el.userInput.scrollHeight, 112),
            320
        );

        el.userInput.style.height = `${height}px`;
    }

    function enhanceRenderedContent() {
        if (!el.resultBox) return;

        el.resultBox.querySelectorAll("table").forEach(table => {
            if (
                table.parentElement?.classList.contains("table-scroll")
            ) {
                return;
            }

            const wrapper = document.createElement("div");

            wrapper.className = "table-scroll";

            table.parentNode.insertBefore(wrapper, table);

            wrapper.appendChild(table);
        });

        el.resultBox.querySelectorAll("a[href]").forEach(anchor => {
            const href = anchor.getAttribute("href") || "";

            if (/^https?:\/\//i.test(href)) {
                anchor.setAttribute("target", "_blank");
                anchor.setAttribute("rel", "noopener noreferrer");
            }
        });
    }

    function updateSessionUI() {
        const hasSession = Boolean(currentThreadId);
        const hasTurns = turns.length > 0;

        if (el.sessionChip) {
            el.sessionChip.classList.toggle(
                "hidden",
                !hasSession || !hasTurns
            );
        }

        if (el.newTripBtn) {
            el.newTripBtn.classList.toggle(
                "hidden",
                !hasSession && !hasTurns
            );
        }

        document.body.classList.toggle("has-result", hasTurns);
    }

    // ============================================================
    // API HELPERS
    // ============================================================

    async function apiRequest(endpoint, body, signal = undefined) {
        const response = await fetch(endpoint, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(body),
            signal
        });

        let data;

        try {
            data = await response.json();
        } catch {
            throw new Error(
                "The server returned an invalid response."
            );
        }

        if (!response.ok) {
            throw new Error(
                data?.error ||
                data?.detail ||
                `Server request failed (${response.status}).`
            );
        }

        if (data?.success === false) {
            throw new Error(
                data.error || "The travel request failed."
            );
        }

        return data;
    }

    function normalizeResponse(data, query, previous = {}) {
        return {
            ...previous,

            query: query || previous.query || "",

            thread_id:
                data.thread_id ||
                previous.thread_id ||
                currentThreadId,

            answer:
                data.answer ||
                data.final_response ||
                previous.answer ||
                "",

            final_response:
                data.final_response ||
                data.answer ||
                previous.final_response ||
                "",

            flight_results:
                data.flight_results ?? previous.flight_results ?? "",

            hotel_results:
                data.hotel_results ?? previous.hotel_results ?? "",

            weather_results:
                data.weather_results ?? previous.weather_results ?? "",

            budget_results:
                data.budget_results ?? previous.budget_results ?? "",

            itinerary:
                data.itinerary ?? previous.itinerary ?? "",

            selected_agents:
                Array.isArray(data.selected_agents)
                    ? data.selected_agents
                    : previous.selected_agents || [],

            trip_constraints:
                data.trip_constraints ||
                previous.trip_constraints ||
                {},

            supervisor_reasoning:
                data.supervisor_reasoning ??
                previous.supervisor_reasoning ??
                "",

            guardrail_allowed:
                data.guardrail_allowed !== undefined
                    ? data.guardrail_allowed
                    : previous.guardrail_allowed ?? true,

            guardrail_reason:
                data.guardrail_reason ??
                previous.guardrail_reason ??
                "",

            requires_approval:
                Boolean(data.requires_approval),

            approval_request:
                data.approval_request ||
                previous.approval_request ||
                "",

            approved:
                data.approved ?? previous.approved ?? null,

            human_feedback:
                data.human_feedback ??
                previous.human_feedback ??
                "",

            revision_count:
                typeof data.revision_count === "number"
                    ? data.revision_count
                    : previous.revision_count ?? 0,

            revision_history:
                Array.isArray(data.revision_history)
                    ? data.revision_history
                    : previous.revision_history || [],

            llm_calls:
                data.llm_calls ?? previous.llm_calls ?? 0,

            created_at:
                previous.created_at ||
                new Date().toISOString()
        };
    }

    // ============================================================
    // HEALTH CHECK
    // ============================================================

    async function checkHealth() {
        if (!el.statusIndicator || !el.statusLabel) return;

        try {
            const response = await fetch(
                HEALTH_ENDPOINT,
                { cache: "no-store" }
            );

            if (!response.ok) {
                throw new Error("API unavailable");
            }

            el.statusIndicator.classList.add("is-online");
            el.statusIndicator.classList.remove("is-offline");

            el.statusLabel.textContent = "Ready";

            el.statusIndicator.title =
                "Travel planner API is online";

        } catch {
            el.statusIndicator.classList.add("is-offline");
            el.statusIndicator.classList.remove("is-online");

            el.statusLabel.textContent = "Offline";

            el.statusIndicator.title =
                "Could not reach the planner API";
        }
    }

    // ============================================================
    // LOADING STATE
    // ============================================================

    function setProgressStage(activeIndex) {
        if (!el.progressSteps) return;

        const steps =
            el.progressSteps.querySelectorAll(".progress-step");

        steps.forEach((step, index) => {
            step.classList.toggle(
                "is-done",
                index < activeIndex
            );

            step.classList.toggle(
                "is-active",
                index === activeIndex
            );
        });
    }

    function startProgressFeedback() {
        if (!el.loadingSection) return;

        const start = Date.now();

        if (el.loadingElapsed) {
            el.loadingElapsed.textContent = "0s";
        }

        setProgressStage(0);

        el.loadingSection.classList.remove("hidden");

        elapsedTimer = setInterval(() => {
            if (el.loadingElapsed) {
                const seconds = Math.floor(
                    (Date.now() - start) / 1000
                );

                el.loadingElapsed.textContent = `${seconds}s`;
            }
        }, 1000);

        let stage = 0;

        const schedule = [3500, 7500, 12500];

        const advance = () => {
            if (stage < 3) {
                stage += 1;

                setProgressStage(stage);

                if (stage < schedule.length) {
                    stageTimer = setTimeout(
                        advance,
                        schedule[stage] - schedule[stage - 1]
                    );
                }
            }
        };

        stageTimer = setTimeout(advance, schedule[0]);
    }

    function stopProgressFeedback() {
        clearInterval(elapsedTimer);
        clearTimeout(stageTimer);

        elapsedTimer = null;
        stageTimer = null;

        if (el.loadingSection) {
            el.loadingSection.classList.add("hidden");
        }
    }

    function setLoading(isLoading, mode = "plan") {
        if (el.sendBtn) {
            el.sendBtn.disabled = isLoading;
        }

        if (el.userInput) {
            el.userInput.disabled = isLoading;
        }

        if (el.btnText) {
            if (!isLoading) {
                el.btnText.textContent = "Plan trip";
            } else if (mode === "revise") {
                el.btnText.textContent = "Revising…";
            } else if (mode === "approve") {
                el.btnText.textContent = "Finalizing…";
            } else {
                el.btnText.textContent = "Planning…";
            }
        }

        if (el.btnArrow) {
            el.btnArrow.classList.toggle("hidden", isLoading);
        }

        if (el.btnLoader) {
            el.btnLoader.classList.toggle("hidden", !isLoading);
        }

        if (el.cancelBtn) {
            el.cancelBtn.classList.toggle("hidden", !isLoading);
        }

        if (el.loadingTitle && el.loadingDescription) {
            if (mode === "revise") {
                el.loadingTitle.textContent = "Updating research & revising your plan";
                el.loadingDescription.textContent =
                    "Applying your feedback, refreshing affected specialists, and rebuilding the draft itinerary.";
            } else if (mode === "approve") {
                el.loadingTitle.textContent = "Finalizing your approved itinerary";
                el.loadingDescription.textContent =
                    "Polishing the approved plan and preparing your export-ready travel document.";
            } else {
                el.loadingTitle.textContent = "Coordinating your travel agents";
                el.loadingDescription.textContent =
                    "The supervisor is reviewing your request and selecting the relevant specialists.";
            }
        }

        if (isLoading) {
            // Immediately hide existing template/result while skeleton loads
            el.resultSection?.classList.add("hidden");
            el.historySection?.classList.add("hidden");
            el.exportBar?.classList.add("hidden");
            startProgressFeedback();
        } else {
            stopProgressFeedback();
        }
    }

    // ============================================================
    // RENDER: AGENT OVERVIEW
    // ============================================================

    function renderAgentOverview(turn) {
        const selected = turn.selected_agents || [];

        if (!selected.length) {
            return `
                <p class="empty-content">
                    No specialist agent information was returned.
                </p>
            `;
        }

        return `
            <div class="agent-list">
                ${selected.map(agentId => {
                    const info = AGENT_INFO[agentId] || {
                        name: agentId,
                        description: "Specialist agent",
                        icon: "•"
                    };

                    return `
                        <div class="agent-item">
                            <div class="agent-item-info">
                                <span class="agent-item-name">
                                    ${escapeHtml(info.icon)}
                                    ${escapeHtml(info.name)}
                                </span>

                                <span class="agent-item-description">
                                    ${escapeHtml(info.description)}
                                </span>
                            </div>

                            <span class="agent-item-status">
                                Selected
                            </span>
                        </div>
                    `;
                }).join("")}
            </div>
        `;
    }

    // ============================================================
    // RENDER: TRIP CONSTRAINTS
    // ============================================================

    function renderConstraints(constraints = {}) {
        const entries = Object.entries(constraints)
            .filter(([, value]) => {
                if (Array.isArray(value)) return value.length > 0;

                return value !== null &&
                    value !== undefined &&
                    value !== "";
            });

        if (!entries.length) {
            return `
                <p class="empty-content">
                    No specific constraints extracted.
                </p>
            `;
        }

        return `
            <div class="constraint-list">
                ${entries.map(([key, value]) => `
                    <div class="constraint-item">
                        <strong>
                            ${escapeHtml(
                                key.replace(/_/g, " ")
                            )}
                        </strong>

                        <span>
                            ${escapeHtml(
                                Array.isArray(value)
                                    ? value.join(", ")
                                    : String(value)
                            )}
                        </span>
                    </div>
                `).join("")}
            </div>
        `;
    }

    // ============================================================
    // RENDER: SPECIALIST RESULT CARDS
    // ============================================================

    function renderSpecialistCard(title, content, icon) {
        if (!formatRawContent(content)) return "";

        return `
            <article class="specialist-card">
                <div class="specialist-card-summary">
                    <h3>
                        ${escapeHtml(icon)}
                        ${escapeHtml(title)}
                    </h3>

                    <span class="card-state">
                        Completed
                    </span>
                </div>

                <div class="specialist-content">
                    ${renderMarkdownSafe(content)}
                </div>
            </article>
        `;
    }

    function renderSpecialistResults(turn) {
        const cards = [
            renderSpecialistCard(
                "Flight Information",
                turn.flight_results,
                "✈"
            ),

            renderSpecialistCard(
                "Hotel Recommendations",
                turn.hotel_results,
                "⌂"
            ),

            renderSpecialistCard(
                "Weather Information",
                turn.weather_results,
                "☁"
            ),

            renderSpecialistCard(
                "Budget Analysis",
                turn.budget_results,
                "₹"
            )
        ].filter(Boolean);

        if (!cards.length) {
            return `
                <p class="empty-content">
                    No specialist results were returned.
                </p>
            `;
        }

        return `
            <div class="specialist-grid">
                ${cards.join("")}
            </div>
        `;
    }

    // ============================================================
    // RENDER: APPROVAL PANEL
    // ============================================================

    function renderApprovalPanel(turn) {
        if (!turn.requires_approval) return "";

        const revisionCount = Number(turn.revision_count || 0);
        const history = Array.isArray(turn.revision_history) ? turn.revision_history : [];
        const draftLabel = revisionCount > 0 ? `Draft v${revisionCount + 1}` : "Draft v1";

        const historyHtml = history.length
            ? `
                <div class="revision-history-list">
                    <strong>Applied changes (${history.length})</strong>
                    <ul>
                        ${history.map(item => `<li>${escapeHtml(item)}</li>`).join("")}
                    </ul>
                </div>
            `
            : "";

        return `
            <section class="approval-panel" id="approvalPanel">

                <div class="approval-heading">
                    <div>
                        <span class="section-eyebrow">
                            HUMAN REVIEW REQUIRED · ${escapeHtml(draftLabel)}
                        </span>

                        <h3>Review your itinerary</h3>
                    </div>

                    <span class="approval-badge">
                        Pending approval
                    </span>
                </div>

                <p class="approval-request">
                    ${escapeHtml(
                        turn.approval_request ||
                        "Review the itinerary below. Request as many changes as you need, or approve to unlock PDF export."
                    )}
                </p>

                ${historyHtml}

                <div class="approval-draft">
                    <div class="approval-draft-heading">
                        Draft itinerary (${escapeHtml(draftLabel)})
                    </div>

                    <div class="approval-draft-content">
                        ${renderMarkdownSafe(turn.itinerary)}
                    </div>
                </div>

                <div class="approval-feedback">
                    <label for="approvalFeedback">
                        Request changes (optional when approving)
                    </label>

                    <textarea
                        id="approvalFeedback"
                        rows="3"
                        placeholder="e.g. Add a budget of 1.5 lakhs, switch to mid-range hotels near Shinjuku, include weather packing tips..."
                    ></textarea>

                    <p class="field-hint">
                        Requesting changes re-runs the supervisor and refreshes relevant research results (flights, hotels, weather, or budget) before generating the next draft.
                    </p>
                </div>

                <div class="approval-actions">
                    <button
                        type="button"
                        class="btn-outline"
                        id="rejectBtn"
                    >
                        Request changes
                    </button>

                    <button
                        type="button"
                        class="btn-primary"
                        id="approveBtn"
                    >
                        Approve itinerary
                    </button>
                </div>

                <p class="approval-note">
                    Download / PDF export unlocks below only after you approve the itinerary.
                </p>

            </section>
        `;
    }

    // ============================================================
    // RENDER: FINAL PLAN
    // ============================================================

    function renderFinalPlan(turn) {
        if (turn.requires_approval) {
            return "";
        }

        const finalContent =
            turn.final_response ||
            turn.answer ||
            turn.itinerary;

        if (!formatRawContent(finalContent)) {
            return "";
        }

        return `
            <section class="final-plan">
                <div class="section-heading">
                    <div>
                        <span class="section-eyebrow">
                            TRAVEL PLAN
                        </span>

                        <h2>Final itinerary</h2>
                    </div>

                    <span class="final-status">
                        ${turn.approved === true
                            ? "Approved"
                            : "Generated"}
                    </span>
                </div>

                <div class="final-plan-content">
                    ${renderMarkdownSafe(finalContent)}
                </div>
            </section>
        `;
    }

    // ============================================================
    // RENDER: GUARDRAIL
    // ============================================================

    function renderGuardrail(turn) {
        if (turn.guardrail_allowed !== false) {
            return "";
        }

        return `
            <div class="guardrail-notice">
                <strong>Request blocked</strong>

                <p>
                    ${escapeHtml(
                        turn.guardrail_reason ||
                        turn.answer ||
                        "This request is outside the travel planner's scope."
                    )}
                </p>
            </div>
        `;
    }

    // ============================================================
    // RENDER: COMPLETE OVERVIEW
    // ============================================================

    function renderOverview(turn) {
        if (turn.guardrail_allowed === false) {
            return renderGuardrail(turn);
        }

        const reasoning = turn.supervisor_reasoning
            ? renderMarkdownSafe(turn.supervisor_reasoning)
            : '<p class="empty-content">No supervisor reasoning returned.</p>';

        return `
            <div class="agent-overview">

                <div class="section-heading">
                    <div>
                        <span class="section-eyebrow">
                            ORCHESTRATION
                        </span>

                        <h2>Supervisor overview</h2>
                    </div>
                </div>

                <div class="overview-block">
                    <h3>Selected agents</h3>

                    ${renderAgentOverview(turn)}
                </div>

                <div class="overview-block">
                    <h3>Supervisor reasoning</h3>

                    <div class="supervisor-details">
                        ${reasoning}
                    </div>
                </div>

                <div class="overview-block">
                    <h3>Extracted trip constraints</h3>

                    ${renderConstraints(turn.trip_constraints)}
                </div>

            </div>

            <section class="specialist-results">
                <div class="section-heading">
                    <div>
                        <span class="section-eyebrow">
                            SPECIALIST OUTPUTS
                        </span>

                        <h2>Research results</h2>
                    </div>
                </div>

                ${renderSpecialistResults(turn)}
            </section>

            ${renderApprovalPanel(turn)}

            ${renderFinalPlan(turn)}
        `;
    }

    // ============================================================
    // RESULT TABS
    // ============================================================

    function getTabContent(turn, tab) {
        switch (tab) {
            case "flights":
                return turn.flight_results;

            case "hotels":
                return turn.hotel_results;

            case "weather":
                return turn.weather_results;

            case "budget":
                return turn.budget_results;

            case "overview":
            default:
                return renderOverview(turn);
        }
    }

    function renderTabs(turn) {
        if (!el.resultTabs) return;

        const tabMap = {
            flights: Boolean(formatRawContent(turn.flight_results)),
            hotels: Boolean(formatRawContent(turn.hotel_results)),
            weather: Boolean(formatRawContent(turn.weather_results)),
            budget: Boolean(formatRawContent(turn.budget_results))
        };

        Object.entries(tabMap).forEach(([name, visible]) => {
            const tabEl = el.resultTabs.querySelector(`[data-tab="${name}"]`);
            if (tabEl) {
                tabEl.classList.toggle("hidden", !visible);
            }
        });

        const hasTabs = Object.values(tabMap).some(Boolean);
        el.resultTabs.classList.toggle("hidden", !hasTabs);

        if (activeTab !== "overview" && !tabMap[activeTab]) {
            activeTab = "overview";
        }

        el.resultTabs.querySelectorAll(".tab").forEach(button => {
            const selected = button.dataset.tab === activeTab;

            button.classList.toggle("is-active", selected);

            button.setAttribute(
                "aria-selected",
                String(selected)
            );
        });
    }

    // ============================================================
    // APPROVAL ACTIONS
    // ============================================================

    async function submitApproval(approved) {
        const turn = getActiveTurn();

        if (!turn) return;

        if (!turn.requires_approval) {
            showError("There is no pending itinerary approval.");
            return;
        }

        if (activeController) return;

        const feedbackElement =
            document.getElementById("approvalFeedback");

        const feedback =
            feedbackElement?.value.trim() || "";

        if (!approved && !feedback) {
            showError(
                "Enter feedback explaining what should be revised."
            );

            feedbackElement?.focus();

            return;
        }

        hideError();

        activeController = new AbortController();

        setLoading(true, approved ? "approve" : "revise");

        let succeeded = false;
        try {
            const data = await apiRequest(
                APPROVAL_ENDPOINT,
                {
                    thread_id: turn.thread_id || currentThreadId,
                    approved,
                    feedback
                },
                activeController.signal
            );

            const updatedTurn = normalizeResponse(
                data,
                turn.query,
                turn
            );

            turns[activeTurnIndex] = updatedTurn;

            currentThreadId =
                updatedTurn.thread_id || currentThreadId;

            persistThreadId();
            saveStoredTurns();

            activeTab = "overview";
            succeeded = true;

            if (updatedTurn.requires_approval) {
                showToast(
                    updatedTurn.revision_count > 0
                        ? `Draft v${updatedTurn.revision_count + 1} updated with fresh research.`
                        : "Revised draft is ready for review."
                );
            } else {
                showToast(
                    approved
                        ? "Itinerary approved — export unlocked below."
                        : "Revision completed."
                );
            }

        } catch (error) {
            if (error.name === "AbortError") {
                showToast("Request cancelled");
            } else {
                showError(
                    error.message ||
                    "Could not process itinerary approval."
                );
            }
        } finally {
            activeController = null;

            setLoading(false);
            renderActiveTurn({ scroll: succeeded });
        }
    }

    function attachApprovalListeners() {
        const approveBtn = document.getElementById("approveBtn");
        const rejectBtn = document.getElementById("rejectBtn");

        approveBtn?.addEventListener("click", () => {
            submitApproval(true);
        });

        rejectBtn?.addEventListener("click", () => {
            submitApproval(false);
        });
    }

    // ============================================================
    // HISTORY
    // ============================================================

    function renderHistory() {
        if (!el.historySection || !el.historyList) return;

        if (turns.length <= 1) {
            el.historySection.classList.add("hidden");
            el.historyList.innerHTML = "";

            return;
        }

        el.historySection.classList.remove("hidden");

        el.historyList.innerHTML = "";

        turns.forEach((turn, index) => {
            const button = document.createElement("button");

            button.type = "button";

            button.className =
                "history-pill" +
                (
                    index === activeTurnIndex
                        ? " is-selected"
                        : ""
                );

            button.textContent =
                turn.query || `Trip ${index + 1}`;

            button.title = turn.query || "";

            button.addEventListener("click", () => {
                activeTurnIndex = index;

                activeTab = "overview";

                renderActiveTurn({ scroll: false });
            });

            el.historyList.appendChild(button);
        });
    }

    // ============================================================
    // RENDER ACTIVE TURN
    // ============================================================

    function renderActiveTurn({ scroll = false } = {}) {
        const turn = getActiveTurn();

        updateSessionUI();

        renderHistory();

        if (!turn) {
            if (el.resultSection) {
                el.resultSection.classList.add("hidden");
            }

            return;
        }

        if (el.threadInfo) {
            el.threadInfo.textContent =
                formatShortId(turn.thread_id || currentThreadId);
        }

        if (el.callsInfo && el.callsDivider) {
            if (
                typeof turn.llm_calls === "number" &&
                turn.llm_calls > 0
            ) {
                el.callsInfo.textContent =
                    `${turn.llm_calls} agent ` +
                    `${turn.llm_calls === 1 ? "step" : "steps"}`;

                el.callsDivider.classList.remove("hidden");
                el.callsInfo.classList.remove("hidden");

            } else {
                el.callsDivider.classList.add("hidden");
                el.callsInfo.classList.add("hidden");
            }
        }

        if (el.revisionInfo && el.revisionDivider) {
            const revCount = Number(turn.revision_count || 0);
            if (revCount > 0) {
                el.revisionInfo.textContent =
                    `${revCount} ${revCount === 1 ? "revision" : "revisions"}`;
                el.revisionDivider.classList.remove("hidden");
                el.revisionInfo.classList.remove("hidden");
            } else {
                el.revisionDivider.classList.add("hidden");
                el.revisionInfo.classList.add("hidden");
            }
        }

        if (el.exportBar) {
            const canExport =
                turn.guardrail_allowed !== false &&
                !turn.requires_approval &&
                turn.approved === true;
            el.exportBar.classList.toggle("hidden", !canExport);
        }

        if (el.activeQueryText && el.activeQueryWrap) {
            if (turn.query) {
                el.activeQueryText.textContent = turn.query;

                el.activeQueryWrap.classList.remove("hidden");
            } else {
                el.activeQueryWrap.classList.add("hidden");
            }
        }

        renderTabs(turn);

        if (el.resultBox) {
            if (activeTab === "overview") {
                el.resultBox.innerHTML = renderOverview(turn);
            } else {
                el.resultBox.innerHTML =
                    renderMarkdownSafe(
                        getTabContent(turn, activeTab)
                    );
            }

            enhanceRenderedContent();
        }

        if (el.resultSection) {
            el.resultSection.classList.remove("hidden");
        }

        attachApprovalListeners();

        if (scroll && el.resultSection) {
            el.resultSection.scrollIntoView({
                behavior: "smooth",
                block: "start"
            });
        }
    }

    // ============================================================
    // SEND TRAVEL REQUEST
    // ============================================================

    async function sendMessage(overrideMessage) {
        if (activeController) return;

        hideError();

        const message = (
            typeof overrideMessage === "string"
                ? overrideMessage
                : el.userInput?.value || ""
        ).trim();

        if (!message) {
            showError("Describe where you want to go first.");

            el.userInput?.focus();

            return;
        }

        lastFailedMessage = message;

        activeController = new AbortController();

        setLoading(true, "plan");

        let succeeded = false;
        try {
            const data = await apiRequest(
                API_ENDPOINT,
                {
                    message,
                    thread_id: currentThreadId
                },
                activeController.signal
            );

            if (!data.thread_id) {
                throw new Error(
                    "The server did not return a thread ID."
                );
            }

            currentThreadId = data.thread_id;

            persistThreadId();

            const newTurn = normalizeResponse(
                data,
                message
            );

            turns.push(newTurn);

            if (turns.length > MAX_STORED_TURNS) {
                turns = turns.slice(-MAX_STORED_TURNS);
            }

            saveStoredTurns();

            activeTurnIndex = turns.length - 1;

            activeTab = "overview";

            lastFailedMessage = "";

            if (el.userInput) {
                el.userInput.value = "";

                autoResizeTextarea();
            }

            succeeded = true;

            if (newTurn.guardrail_allowed === false) {
                showToast("Request blocked by travel guardrail.");
            } else if (newTurn.requires_approval) {
                showToast("Draft itinerary ready for review.");
            } else {
                showToast("Travel response generated.");
            }

        } catch (error) {
            if (error.name === "AbortError") {
                showToast("Generation cancelled");
            } else {
                showError(
                    error.message ||
                    "Something went wrong. Please try again.",
                    true
                );
            }
        } finally {
            activeController = null;

            setLoading(false);
            renderActiveTurn({ scroll: succeeded });
        }
    }

    // ============================================================
    // CANCEL REQUEST
    // ============================================================

    function cancelRequest() {
        if (activeController) {
            activeController.abort();
        }
    }

    // ============================================================
    // NEW TRIP
    // ============================================================

    function startNewTrip() {
        if (activeController) {
            activeController.abort();
        }

        currentThreadId = null;

        turns = [];

        activeTurnIndex = -1;

        activeTab = "overview";

        lastFailedMessage = "";

        localStorage.removeItem(STORAGE_THREAD_KEY);
        localStorage.removeItem(STORAGE_TURNS_KEY);

        if (el.userInput) {
            el.userInput.value = "";

            autoResizeTextarea();
        }

        hideError();

        renderActiveTurn({ scroll: false });

        window.scrollTo({
            top: 0,
            behavior: "smooth"
        });

        el.userInput?.focus();

        showToast("New trip started");
    }

    // ============================================================
    // COPY RESULT
    // ============================================================

    async function copyResult() {
        const turn = getActiveTurn();

        if (!turn) return;

        const text =
            el.resultBox?.innerText?.trim() ||
            turn.final_response ||
            turn.answer ||
            "";

        if (!text) return;

        try {
            await navigator.clipboard.writeText(text);

            if (el.copyBtnText) {
                el.copyBtnText.textContent = "Copied";

                setTimeout(() => {
                    el.copyBtnText.textContent = "Copy";
                }, 1500);
            }

            showToast("Copied to clipboard");

        } catch {
            showError("Could not copy to clipboard.");
        }
    }

    // ============================================================
    // COPY THREAD ID
    // ============================================================

    async function copyThreadId() {
        const turn = getActiveTurn();

        const id =
            turn?.thread_id ||
            currentThreadId;

        if (!id) return;

        try {
            await navigator.clipboard.writeText(id);

            showToast("Thread ID copied");

        } catch {
            showError("Could not copy thread ID.");
        }
    }

    // ============================================================
    // PDF EXPORT
    // ============================================================

    function buildPdfSections(turn) {
        const dateLabel = new Date().toLocaleDateString(
            undefined,
            {
                year: "numeric",
                month: "short",
                day: "numeric"
            }
        );

        const constraints = turn.trip_constraints || {};
        const constraintItems = Object.entries(constraints)
            .filter(([, value]) => {
                if (Array.isArray(value)) return value.length > 0;
                return value !== null && value !== undefined && value !== "";
            })
            .map(([key, value]) => `
                <div class="pdf-summary-item">
                    <strong>${escapeHtml(key.replace(/_/g, " "))}</strong>
                    <span>${escapeHtml(Array.isArray(value) ? value.join(", ") : String(value))}</span>
                </div>
            `)
            .join("");

        const finalMarkdown = turn.final_response || turn.answer || turn.itinerary || "";
        const sectionDefs = [
            {
                eyebrow: "Section 01 · Overview & Itinerary",
                title: "Trip Overview & Final Itinerary",
                body: `
                    <div class="pdf-query-box">
                        <strong>Request</strong>${escapeHtml(turn.query || "Travel Plan")}
                    </div>
                    ${constraintItems ? `<div class="pdf-summary-grid">${constraintItems}</div>` : ""}
                    ${turn.supervisor_reasoning
                        ? `<div class="pdf-orchestration-note"><strong>Orchestration summary:</strong> ${escapeHtml(turn.supervisor_reasoning)}</div>`
                        : ""}
                    <div class="prose">${renderMarkdownSafe(finalMarkdown)}</div>
                `
            }
        ];

        const optionalSections = [
            { key: "flight_results", label: "Flights", title: "Flight Information" },
            { key: "hotel_results", label: "Stays", title: "Hotel Recommendations" },
            { key: "weather_results", label: "Weather", title: "Weather & Forecast" },
            { key: "budget_results", label: "Budget", title: "Budget Assessment" }
        ];

        let sectionNum = 2;
        optionalSections.forEach(({ key, label, title }) => {
            const raw = formatRawContent(turn[key]);
            if (!raw) return;
            const numLabel = String(sectionNum++).padStart(2, "0");
            sectionDefs.push({
                eyebrow: `Section ${numLabel} · ${label}`,
                title,
                body: `<div class="prose">${renderMarkdownSafe(raw)}</div>`
            });
        });

        return sectionDefs.map(sec => {
            const elSec = document.createElement("section");
            elSec.className = "pdf-bundle-section";
            elSec.innerHTML = `
                <div class="pdf-cover-bar">
                    <span class="pdf-cover-brand">WanderGraph</span>
                    <span class="pdf-cover-meta">${escapeHtml(dateLabel)}${turn.thread_id ? " · " + escapeHtml(formatShortId(turn.thread_id)) : ""}</span>
                </div>
                <div class="pdf-section-header">
                    <span class="pdf-section-eyebrow">${escapeHtml(sec.eyebrow)}</span>
                    <h1 class="pdf-section-title">${escapeHtml(sec.title)}</h1>
                </div>
                ${sec.body}
            `;

            elSec.querySelectorAll("table").forEach(table => {
                const box = document.createElement("div");
                box.className = "table-scroll";
                table.parentNode.insertBefore(box, table);
                box.appendChild(table);
            });

            return { title: sec.title, element: elSec };
        });
    }

    async function downloadPDF() {
        const turn = getActiveTurn();

        if (!turn) {
            showError("No travel plan available to export.");
            return;
        }

        if (turn.requires_approval || turn.approved !== true) {
            showError(
                "Approve the itinerary first to unlock the complete PDF export."
            );
            return;
        }

        if (typeof html2pdf === "undefined") {
            window.print();
            return;
        }

        if (el.downloadBtn) {
            el.downloadBtn.disabled = true;
        }

        if (el.downloadBtnText) {
            el.downloadBtnText.textContent = "Preparing PDF…";
        }

        const safeSlug = (turn.query || "travel-plan")
            .toLowerCase()
            .replace(/[^a-z0-9]+/g, "-")
            .replace(/^-|-$/g, "")
            .slice(0, 42);

        const stage = document.createElement("div");
        stage.className = "pdf-stage";
        document.body.appendChild(stage);

        try {
            if (document.fonts && document.fonts.ready) {
                await document.fonts.ready;
            }

            const sections = buildPdfSections(turn);
            const marginX = 12;      // mm left/right margin
            const marginTop = 12;    // mm top margin
            const marginBottom = 16; // mm bottom margin (room for footer)
            const pageWidth = 210;   // A4 portrait mm
            const pageHeight = 297;  // A4 portrait mm
            const contentWidth = pageWidth - marginX * 2;
            const contentHeight = pageHeight - marginTop - marginBottom;

            let pdf = null;
            const pageTitles = [];

            const getCleanPdfInstance = async () => {
                if (window.jspdf && typeof window.jspdf.jsPDF === "function") {
                    return new window.jspdf.jsPDF({
                        unit: "mm",
                        format: "a4",
                        orientation: "portrait"
                    });
                }
                if (typeof window.jsPDF === "function") {
                    return new window.jsPDF({
                        unit: "mm",
                        format: "a4",
                        orientation: "portrait"
                    });
                }
                // Fallback: extract bundled jsPDF from html2pdf using a clean empty page
                const blank = document.createElement("div");
                blank.style.width = "10px";
                blank.style.height = "10px";
                blank.style.background = "#ffffff";
                stage.innerHTML = "";
                stage.appendChild(blank);
                const instance = await html2pdf()
                    .set({
                        html2canvas: { scale: 1, backgroundColor: "#ffffff", logging: false },
                        jsPDF: { unit: "mm", format: "a4", orientation: "portrait" }
                    })
                    .from(blank)
                    .toPdf()
                    .get("pdf");
                instance.addPage();
                instance.deletePage(1);
                return instance;
            };

            pdf = await getCleanPdfInstance();

            for (let sIdx = 0; sIdx < sections.length; sIdx++) {
                const { title, element } = sections[sIdx];
                stage.innerHTML = "";
                stage.appendChild(element);

                // Wait two frames so fonts, grids, and tables finish laying out
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));

                const canvas = await html2pdf()
                    .set({
                        html2canvas: {
                            scale: 2,
                            useCORS: true,
                            backgroundColor: "#ffffff",
                            logging: false,
                            windowWidth: 712
                        }
                    })
                    .from(element)
                    .toCanvas()
                    .get("canvas");

                if (!canvas || canvas.width === 0 || canvas.height === 0) {
                    continue;
                }

                // Scale canvas to fit exact printable A4 width
                const pxPerMm = canvas.width / contentWidth;
                const sliceHeightPx = Math.floor(contentHeight * pxPerMm);
                const minRemainderPx = 18; // avoid near-empty trailing blank slices

                let offsetY = 0;
                let firstSliceOfSection = true;

                while (offsetY < canvas.height) {
                    const remainingPx = canvas.height - offsetY;
                    if (!firstSliceOfSection && remainingPx <= minRemainderPx) {
                        break;
                    }

                    const currentSlicePx = Math.min(sliceHeightPx, remainingPx);
                    const sliceCanvas = document.createElement("canvas");
                    sliceCanvas.width = canvas.width;
                    sliceCanvas.height = currentSlicePx;

                    const ctx = sliceCanvas.getContext("2d");
                    ctx.fillStyle = "#ffffff";
                    ctx.fillRect(0, 0, sliceCanvas.width, sliceCanvas.height);
                    ctx.drawImage(
                        canvas,
                        0,
                        offsetY,
                        canvas.width,
                        currentSlicePx,
                        0,
                        0,
                        canvas.width,
                        currentSlicePx
                    );

                    // Skip adding a new page only for the very first page of the whole PDF
                    if (pageTitles.length > 0) {
                        pdf.addPage();
                    }

                    const imgData = sliceCanvas.toDataURL("image/jpeg", 0.94);
                    const sliceHeightMm = currentSlicePx / pxPerMm;
                    pdf.addImage(
                        imgData,
                        "JPEG",
                        marginX,
                        marginTop,
                        contentWidth,
                        sliceHeightMm
                    );

                    pageTitles.push(title);
                    offsetY += currentSlicePx;
                    firstSliceOfSection = false;
                }
            }

            if (!pdf || pageTitles.length === 0) {
                throw new Error("Empty PDF content");
            }

            // Stamp crisp running footer with section name + page number
            const totalPages = pageTitles.length;
            for (let p = 1; p <= totalPages; p++) {
                pdf.setPage(p);
                pdf.setDrawColor(228, 224, 215);
                pdf.setLineWidth(0.25);
                pdf.line(marginX, pageHeight - 11.5, pageWidth - marginX, pageHeight - 11.5);

                pdf.setFont("helvetica", "normal");
                pdf.setFontSize(8);
                pdf.setTextColor(127, 122, 112);
                pdf.text(`WanderGraph  ·  ${pageTitles[p - 1]}`, marginX, pageHeight - 7);
                pdf.text(`Page ${p} of ${totalPages}`, pageWidth - marginX, pageHeight - 7, {
                    align: "right"
                });
            }

            pdf.save(`wandergraph-${safeSlug || "plan"}-complete.pdf`);
            showToast(`Exported complete PDF (${totalPages} ${totalPages === 1 ? "page" : "pages"})`);
        } catch (error) {
            console.error("PDF export failed:", error);
            showError(
                "Could not export PDF. Try your browser's Print dialog."
            );
        } finally {
            stage.remove();

            if (el.downloadBtn) {
                el.downloadBtn.disabled = false;
            }

            if (el.downloadBtnText) {
                el.downloadBtnText.textContent = "Export complete PDF";
            }
        }
    }

    // ============================================================
    // EVENT LISTENERS
    // ============================================================

    el.sendBtn?.addEventListener("click", () => {
        sendMessage();
    });

    el.cancelBtn?.addEventListener("click", cancelRequest);

    el.newTripBtn?.addEventListener("click", startNewTrip);

    el.copyBtn?.addEventListener("click", copyResult);

    el.downloadBtn?.addEventListener("click", downloadPDF);

    el.threadCopyBtn?.addEventListener("click", copyThreadId);

    el.dismissErrorBtn?.addEventListener("click", hideError);

    el.retryBtn?.addEventListener("click", () => {
        if (lastFailedMessage) {
            sendMessage(lastFailedMessage);
        }
    });

    el.refineBtn?.addEventListener("click", () => {
        el.userInput?.focus();

        el.userInput?.scrollIntoView({
            behavior: "smooth",
            block: "center"
        });
    });

    el.userInput?.addEventListener(
        "input",
        autoResizeTextarea
    );

    el.userInput?.addEventListener("keydown", event => {
        if (
            (event.ctrlKey || event.metaKey) &&
            event.key === "Enter"
        ) {
            event.preventDefault();

            sendMessage();
        }
    });

    el.suggestions?.addEventListener("click", event => {
        const chip = event.target.closest(".suggestion-chip");

        if (!chip) return;

        const prompt = chip.dataset.prompt || "";

        el.userInput.value = prompt;

        autoResizeTextarea();

        el.userInput.focus();
    });

    el.resultTabs?.addEventListener("click", event => {
        const tab = event.target.closest(".tab");

        if (!tab || tab.classList.contains("hidden")) {
            return;
        }

        const nextTab = tab.dataset.tab;

        if (!nextTab || nextTab === activeTab) {
            return;
        }

        activeTab = nextTab;

        renderActiveTurn({ scroll: false });
    });

    window.addEventListener(
        "scroll",
        () => {
            el.header?.classList.toggle(
                "is-scrolled",
                window.scrollY > 8
            );
        },
        { passive: true }
    );

    // ============================================================
    // INITIALIZATION
    // ============================================================

    if (
        /Mac|iPhone|iPad/i.test(
            navigator.platform || navigator.userAgent
        )
    ) {
        if (el.shortcutHint) {
            el.shortcutHint.innerHTML =
                "<kbd>⌘</kbd> + <kbd>Enter</kbd> to plan";
        }
    }

    autoResizeTextarea();

    checkHealth();

    renderActiveTurn({ scroll: false });

})();
