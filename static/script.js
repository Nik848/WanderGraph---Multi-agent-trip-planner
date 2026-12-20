(() => {
    "use strict";

    const STORAGE_THREAD_KEY = "travel_thread_id";
    const STORAGE_TURNS_KEY = "travel_turns_v1";
    const MAX_STORED_TURNS = 10;

    // State
    let currentThreadId = localStorage.getItem(STORAGE_THREAD_KEY) || null;
    let turns = loadStoredTurns();
    let activeTurnIndex = turns.length > 0 ? turns.length - 1 : -1;
    let activeTab = "overview";
    let activeController = null;
    let lastFailedMessage = "";
    let elapsedTimer = null;
    let stageTimer = null;
    let toastTimer = null;

    // Elements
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
        loadingElapsed: document.getElementById("loadingElapsed"),
        progressSteps: document.getElementById("progressSteps"),
        historySection: document.getElementById("historySection"),
        historyList: document.getElementById("historyList"),
        resultSection: document.getElementById("resultSection"),
        threadCopyBtn: document.getElementById("threadCopyBtn"),
        threadInfo: document.getElementById("threadInfo"),
        callsDivider: document.getElementById("callsDivider"),
        callsInfo: document.getElementById("callsInfo"),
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
        toast: document.getElementById("toast"),
    };

    // Configure marked once if available
    if (typeof marked !== "undefined" && typeof marked.setOptions === "function") {
        marked.setOptions({
            gfm: true,
            breaks: true,
        });
    }

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------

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
            // Ignore quota errors
        }
    }

    function formatShortId(id) {
        if (!id) return "";
        const clean = id.replace(/^user_/, "");
        return clean.length > 10 ? `#${clean.slice(0, 8)}` : `#${clean}`;
    }

    function showToast(message) {
        el.toast.textContent = message;
        el.toast.classList.remove("hidden");
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => {
            el.toast.classList.add("hidden");
        }, 2000);
    }

    function autoResizeTextarea() {
        const input = el.userInput;
        input.style.height = "auto";
        const nextHeight = Math.min(Math.max(input.scrollHeight, 112), 320);
        input.style.height = `${nextHeight}px`;
    }

    function escapeHtml(value) {
        return String(value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function formatRawContent(content) {
        if (content === null || content === undefined) return "";
        if (typeof content === "string") {
            const trimmed = content.trim();
            if (!trimmed) return "";
            // Pretty-print JSON strings if returned raw
            if (
                (trimmed.startsWith("{") && trimmed.endsWith("}")) ||
                (trimmed.startsWith("[") && trimmed.endsWith("]"))
            ) {
                try {
                    const obj = JSON.parse(trimmed);
                    return "```json\n" + JSON.stringify(obj, null, 2) + "\n```";
                } catch {
                    return trimmed;
                }
            }
            return trimmed;
        }
        try {
            return "```json\n" + JSON.stringify(content, null, 2) + "\n```";
        } catch {
            return String(content);
        }
    }

    function renderMarkdownSafe(markdown) {
        const text = formatRawContent(markdown);
        if (!text) return "";

        if (typeof marked === "undefined") {
            return `<pre>${escapeHtml(text)}</pre>`;
        }

        const rawHtml = marked.parse(text);
        if (typeof DOMPurify !== "undefined") {
            return DOMPurify.sanitize(rawHtml, {
                USE_PROFILES: { html: true },
                ADD_ATTR: ["target", "rel"],
            });
        }

        // Minimal fallback sanitizer if DOMPurify CDN fails to load
        const template = document.createElement("template");
        template.innerHTML = rawHtml;
        template.content
            .querySelectorAll("script, iframe, object, embed, style, link, meta")
            .forEach((node) => node.remove());
        template.content.querySelectorAll("*").forEach((node) => {
            [...node.attributes].forEach((attr) => {
                const name = attr.name.toLowerCase();
                const val = attr.value.trim().toLowerCase();
                if (name.startsWith("on") || ((name === "href" || name === "src") && val.startsWith("javascript:"))) {
                    node.removeAttribute(attr.name);
                }
            });
        });
        return template.innerHTML;
    }

    function enhanceRenderedContent() {
        // Wrap tables for horizontal scrolling on narrow viewports
        el.resultBox.querySelectorAll("table").forEach((table) => {
            if (table.parentElement && table.parentElement.classList.contains("table-scroll")) {
                return;
            }
            const wrapper = document.createElement("div");
            wrapper.className = "table-scroll";
            table.parentNode.insertBefore(wrapper, table);
            wrapper.appendChild(table);
        });

        // Open external links safely in a new tab
        el.resultBox.querySelectorAll("a[href]").forEach((anchor) => {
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

        el.sessionChip.classList.toggle("hidden", !hasSession || !hasTurns);
        el.newTripBtn.classList.toggle("hidden", !hasSession && !hasTurns);
        document.body.classList.toggle("has-result", hasTurns);
    }

    // ------------------------------------------------------------------
    // Health Check
    // ------------------------------------------------------------------

    async function checkHealth() {
        try {
            const response = await fetch("/health", { cache: "no-store" });
            if (!response.ok) throw new Error("Unhealthy");
            el.statusIndicator.classList.add("is-online");
            el.statusIndicator.classList.remove("is-offline");
            el.statusLabel.textContent = "Ready";
            el.statusIndicator.title = "Travel planner API is online";
        } catch {
            el.statusIndicator.classList.add("is-offline");
            el.statusIndicator.classList.remove("is-online");
            el.statusLabel.textContent = "Offline";
            el.statusIndicator.title = "Could not reach the planner API";
        }
    }

    // ------------------------------------------------------------------
    // Error & Loading UI
    // ------------------------------------------------------------------

    function showError(message, canRetry = false) {
        el.errorMessage.textContent = message;
        el.retryBtn.classList.toggle("hidden", !canRetry);
        el.errorBox.classList.remove("hidden");
    }

    function hideError() {
        el.errorBox.classList.add("hidden");
        el.errorMessage.textContent = "";
    }

    function setProgressStage(activeIndex) {
        const steps = el.progressSteps.querySelectorAll(".progress-step");
        steps.forEach((step, idx) => {
            step.classList.toggle("is-done", idx < activeIndex);
            step.classList.toggle("is-active", idx === activeIndex);
        });
    }

    function startProgressFeedback() {
        const start = Date.now();
        el.loadingElapsed.textContent = "0s";
        setProgressStage(0);
        el.loadingSection.classList.remove("hidden");

        elapsedTimer = setInterval(() => {
            const seconds = Math.floor((Date.now() - start) / 1000);
            el.loadingElapsed.textContent = `${seconds}s`;
        }, 1000);

        let stage = 0;
        const schedule = [3500, 7500, 12500];
        const advance = () => {
            if (stage < 3) {
                stage += 1;
                setProgressStage(stage);
                if (stage < schedule.length) {
                    stageTimer = setTimeout(advance, schedule[stage] - schedule[stage - 1]);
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
        el.loadingSection.classList.add("hidden");
    }

    function setLoading(isLoading) {
        el.sendBtn.disabled = isLoading;
        el.userInput.disabled = isLoading;
        el.btnText.textContent = isLoading ? "Planning…" : "Plan trip";
        el.btnArrow.classList.toggle("hidden", isLoading);
        el.btnLoader.classList.toggle("hidden", !isLoading);
        el.cancelBtn.classList.toggle("hidden", !isLoading);

        if (isLoading) {
            startProgressFeedback();
        } else {
            stopProgressFeedback();
        }
    }

    // ------------------------------------------------------------------
    // Rendering Results & History
    // ------------------------------------------------------------------

    function getActiveTurn() {
        if (activeTurnIndex < 0 || activeTurnIndex >= turns.length) return null;
        return turns[activeTurnIndex];
    }

    function renderHistory() {
        if (turns.length <= 1) {
            el.historySection.classList.add("hidden");
            el.historyList.innerHTML = "";
            return;
        }

        el.historySection.classList.remove("hidden");
        el.historyList.innerHTML = "";

        turns.forEach((turn, idx) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "history-pill" + (idx === activeTurnIndex ? " is-selected" : "");
            btn.textContent = turn.query || `Trip ${idx + 1}`;
            btn.title = turn.query || "";
            btn.addEventListener("click", () => {
                activeTurnIndex = idx;
                activeTab = "overview";
                renderActiveTurn({ scroll: false });
            });
            el.historyList.appendChild(btn);
        });
    }

    function getTabContent(turn, tab) {
        if (tab === "flights") return turn.flight_results || "";
        if (tab === "hotels") return turn.hotel_results || "";
        return turn.answer || "";
    }

    function renderTabs(turn) {
        const hasFlights = Boolean(formatRawContent(turn.flight_results));
        const hasHotels = Boolean(formatRawContent(turn.hotel_results));

        const flightTab = el.resultTabs.querySelector('[data-tab="flights"]');
        const hotelTab = el.resultTabs.querySelector('[data-tab="hotels"]');

        flightTab.classList.toggle("hidden", !hasFlights);
        hotelTab.classList.toggle("hidden", !hasHotels);

        const showTabBar = hasFlights || hasHotels;
        el.resultTabs.classList.toggle("hidden", !showTabBar);

        if ((activeTab === "flights" && !hasFlights) || (activeTab === "hotels" && !hasHotels)) {
            activeTab = "overview";
        }

        el.resultTabs.querySelectorAll(".tab").forEach((btn) => {
            const isSelected = btn.dataset.tab === activeTab;
            btn.classList.toggle("is-active", isSelected);
            btn.setAttribute("aria-selected", String(isSelected));
        });
    }

    function renderActiveTurn({ scroll = false } = {}) {
        const turn = getActiveTurn();
        updateSessionUI();
        renderHistory();

        if (!turn) {
            el.resultSection.classList.add("hidden");
            return;
        }

        el.threadInfo.textContent = formatShortId(turn.thread_id || currentThreadId);
        if (typeof turn.llm_calls === "number" && turn.llm_calls > 0) {
            el.callsInfo.textContent = `${turn.llm_calls} agent ${turn.llm_calls === 1 ? "step" : "steps"}`;
            el.callsDivider.classList.remove("hidden");
            el.callsInfo.classList.remove("hidden");
        } else {
            el.callsDivider.classList.add("hidden");
            el.callsInfo.classList.add("hidden");
        }

        if (turn.query) {
            el.activeQueryText.textContent = turn.query;
            el.activeQueryWrap.classList.remove("hidden");
        } else {
            el.activeQueryWrap.classList.add("hidden");
        }

        renderTabs(turn);

        const content = getTabContent(turn, activeTab);
        el.resultBox.innerHTML = renderMarkdownSafe(content);
        enhanceRenderedContent();

        el.resultSection.classList.remove("hidden");

        if (scroll) {
            el.resultSection.scrollIntoView({ behavior: "smooth", block: "start" });
        }
    }

    // ------------------------------------------------------------------
    // Actions
    // ------------------------------------------------------------------

    async function sendMessage(overrideMessage) {
        if (activeController) return;

        hideError();

        const message = (typeof overrideMessage === "string" ? overrideMessage : el.userInput.value).trim();
        if (!message) {
            showError("Describe where you want to go first.");
            el.userInput.focus();
            return;
        }

        lastFailedMessage = message;
        activeController = new AbortController();
        setLoading(true);

        try {
            const response = await fetch("/api/travel", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    message,
                    thread_id: currentThreadId,
                }),
                signal: activeController.signal,
            });

            let data = null;
            try {
                data = await response.json();
            } catch {
                throw new Error("Received an unexpected response from the server.");
            }

            if (!response.ok || !data || !data.success) {
                throw new Error((data && data.error) || "Could not generate a travel plan.");
            }

            currentThreadId = data.thread_id;
            localStorage.setItem(STORAGE_THREAD_KEY, currentThreadId);

            turns.push({
                query: message,
                thread_id: data.thread_id,
                answer: data.answer || "",
                flight_results: data.flight_results || "",
                hotel_results: data.hotel_results || "",
                itinerary: data.itinerary || "",
                llm_calls: data.llm_calls ?? null,
                created_at: new Date().toISOString(),
            });
            if (turns.length > MAX_STORED_TURNS) {
                turns = turns.slice(-MAX_STORED_TURNS);
            }
            saveStoredTurns();

            activeTurnIndex = turns.length - 1;
            activeTab = "overview";
            lastFailedMessage = "";

            el.userInput.value = "";
            autoResizeTextarea();

            renderActiveTurn({ scroll: true });
        } catch (error) {
            if (error.name === "AbortError") {
                showToast("Generation cancelled");
            } else {
                showError(error.message || "Something went wrong. Please try again.", true);
            }
        } finally {
            activeController = null;
            setLoading(false);
        }
    }

    function cancelRequest() {
        if (activeController) {
            activeController.abort();
        }
    }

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

        el.userInput.value = "";
        autoResizeTextarea();
        hideError();
        renderActiveTurn({ scroll: false });
        window.scrollTo({ top: 0, behavior: "smooth" });
        el.userInput.focus();
    }

    async function copyResult() {
        const text = el.resultBox.innerText.trim();
        if (!text) return;

        try {
            await navigator.clipboard.writeText(text);
            el.copyBtnText.textContent = "Copied";
            showToast("Copied to clipboard");
            setTimeout(() => {
                el.copyBtnText.textContent = "Copy";
            }, 1500);
        } catch {
            showError("Could not copy to clipboard.");
        }
    }

    async function copyThreadId() {
        const turn = getActiveTurn();
        const id = (turn && turn.thread_id) || currentThreadId;
        if (!id) return;

        try {
            await navigator.clipboard.writeText(id);
            showToast("Thread ID copied");
        } catch {
            showError("Could not copy thread ID.");
        }
    }

    function downloadPDF() {
        const turn = getActiveTurn();
        if (!turn || !el.pdfContent) {
            showError("No travel plan available to export.");
            return;
        }

        if (typeof html2pdf === "undefined") {
            window.print();
            return;
        }

        el.downloadBtn.disabled = true;
        el.downloadBtnText.textContent = "Exporting…";

        const dateLabel = new Date().toLocaleDateString(undefined, {
            year: "numeric",
            month: "short",
            day: "numeric",
        });
        el.pdfDate.textContent = dateLabel;
        el.pdfContent.classList.add("is-exporting");

        const safeSlug = (turn.query || "travel-plan")
            .toLowerCase()
            .replace(/[^a-z0-9]+/g, "-")
            .replace(/^-|-$/g, "")
            .slice(0, 42);

        const options = {
            margin: [0.5, 0.55, 0.55, 0.55],
            filename: `wandergraph-${safeSlug || "plan"}.pdf`,
            image: { type: "jpeg", quality: 0.96 },
            html2canvas: {
                scale: 2,
                useCORS: true,
                backgroundColor: "#ffffff",
            },
            jsPDF: {
                unit: "in",
                format: "a4",
                orientation: "portrait",
            },
            pagebreak: { mode: ["css", "legacy"] },
        };

        html2pdf()
            .set(options)
            .from(el.pdfContent)
            .save()
            .then(() => {
                showToast("PDF exported");
            })
            .catch(() => {
                showError("Could not export PDF. You can also use your browser's Print dialog.");
            })
            .finally(() => {
                el.pdfContent.classList.remove("is-exporting");
                el.downloadBtn.disabled = false;
                el.downloadBtnText.textContent = "Export PDF";
            });
    }

    // ------------------------------------------------------------------
    // Event Listeners
    // ------------------------------------------------------------------

    el.sendBtn.addEventListener("click", () => sendMessage());
    el.cancelBtn.addEventListener("click", cancelRequest);
    el.newTripBtn.addEventListener("click", startNewTrip);
    el.copyBtn.addEventListener("click", copyResult);
    el.downloadBtn.addEventListener("click", downloadPDF);
    el.threadCopyBtn.addEventListener("click", copyThreadId);
    el.dismissErrorBtn.addEventListener("click", hideError);

    el.retryBtn.addEventListener("click", () => {
        if (lastFailedMessage) {
            sendMessage(lastFailedMessage);
        }
    });

    el.refineBtn.addEventListener("click", () => {
        el.userInput.focus();
        el.userInput.scrollIntoView({ behavior: "smooth", block: "center" });
    });

    el.userInput.addEventListener("input", autoResizeTextarea);

    el.userInput.addEventListener("keydown", (event) => {
        if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
            event.preventDefault();
            sendMessage();
        }
    });

    el.suggestions.addEventListener("click", (event) => {
        const chip = event.target.closest(".suggestion-chip");
        if (!chip) return;
        const prompt = chip.dataset.prompt || "";
        el.userInput.value = prompt;
        autoResizeTextarea();
        el.userInput.focus();
    });

    el.resultTabs.addEventListener("click", (event) => {
        const tab = event.target.closest(".tab");
        if (!tab || tab.classList.contains("hidden")) return;
        const nextTab = tab.dataset.tab;
        if (!nextTab || nextTab === activeTab) return;
        activeTab = nextTab;
        const turn = getActiveTurn();
        if (turn) {
            renderTabs(turn);
            el.resultBox.innerHTML = renderMarkdownSafe(getTabContent(turn, activeTab));
            enhanceRenderedContent();
        }
    });

    window.addEventListener("scroll", () => {
        el.header.classList.toggle("is-scrolled", window.scrollY > 8);
    }, { passive: true });

    // ------------------------------------------------------------------
    // Init
    // ------------------------------------------------------------------

    // Adapt shortcut hint for macOS
    if (/Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent)) {
        el.shortcutHint.innerHTML = "<kbd>⌘</kbd> + <kbd>Enter</kbd> to plan";
    }

    autoResizeTextarea();
    checkHealth();
    renderActiveTurn({ scroll: false });
})();
