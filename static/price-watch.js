const PRODUCTS = ["BTC-USD", "ETH-USD"];
const POLL_MS = 60_000;
const STALE_MS = 90_000;
const REQUEST_TIMEOUT_MS = 25_000;
const currency = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
const candleTime = new Intl.DateTimeFormat(undefined, {
    month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short",
});

const positive = (value) => Number.isFinite(value) && value > 0;
const candleEnd = (value) => Number.isSafeInteger(value) && value > 0 && value <= 8_640_000_000_000;
const key = (product) => `coinbase-paper.watch.${product}`;
const emptyTargets = () => ({ upper: null, lower: null, upperHit: null, lowerHit: null });

export function recordTargetHits(targets, quote) {
    const { upper, lower, upperHit, lowerHit } = targets;
    const above = positive(upper) && !upperHit && quote.price >= upper;
    const below = positive(lower) && !lowerHit && quote.price <= lower;
    if (!above && !below) return targets;
    return { ...targets, upperHit: above ? quote : upperHit, lowerHit: below ? quote : lowerHit };
}

function loadTargets(product, fallback = emptyTargets()) {
    let value;
    try {
        value = localStorage.getItem(key(product));
    } catch {
        return fallback;
    }
    try {
        const raw = JSON.parse(value);
        if (!raw || typeof raw !== "object") return emptyTargets();
        const upper = positive(raw.upper) ? raw.upper : null;
        const lower = positive(raw.lower) ? raw.lower : null;
        if (upper !== null && lower !== null && lower >= upper) return emptyTargets();
        const upperHit = raw.upperHit;
        const lowerHit = raw.lowerHit;
        return {
            upper,
            lower,
            upperHit: upper !== null && candleEnd(upperHit?.end) && positive(upperHit.price) &&
                upperHit.price >= upper ? upperHit : null,
            lowerHit: lower !== null && candleEnd(lowerHit?.end) && positive(lowerHit.price) &&
                lowerHit.price <= lower ? lowerHit : null,
        };
    } catch {
        return emptyTargets();
    }
}

function saveTargets(item, targets) {
    item.targets = targets;
    try {
        localStorage.setItem(key(item.product), JSON.stringify(targets));
        return true;
    } catch {
        return false;
    }
}

function renderTargets(item) {
    const lines = [];
    for (const direction of ["upper", "lower"]) {
        const target = item.targets[direction];
        if (target === null) continue;
        const title = direction === "upper" ? "Upper" : "Lower";
        const hit = item.targets[`${direction}Hit`];
        if (hit) {
            lines.push(`${title} target ${currency.format(target)} reached at ${currency.format(hit.price)} on ${candleTime.format(hit.end * 1000)}.`);
        } else {
            lines.push(`${title} target ${currency.format(target)} armed.`);
        }
    }
    item.alert.textContent = lines.join(" ") || "No price targets saved.";
}

function setInputs(item) {
    item.upper.value = item.targets.upper ?? "";
    item.lower.value = item.targets.lower ?? "";
}

function setupTargets(item) {
    setInputs(item);
    renderTargets(item);
    item.upper.disabled = item.lower.disabled = item.save.disabled = false;
    item.save.addEventListener("click", () => {
        const upper = item.upper.value.trim() === "" ? null : item.upper.valueAsNumber;
        const lower = item.lower.value.trim() === "" ? null : item.lower.valueAsNumber;
        if (item.upper.validity.badInput || item.lower.validity.badInput ||
            (upper !== null && !positive(upper)) || (lower !== null && !positive(lower))) {
            item.alert.textContent = "Enter positive prices or leave the fields blank.";
            return;
        }
        if (upper !== null && lower !== null && lower >= upper) {
            item.alert.textContent = "The lower target must be below the upper target.";
            return;
        }
        const saved = saveTargets(item, { ...emptyTargets(), upper, lower });
        renderTargets(item);
        if (!saved) item.alert.textContent += " Browser storage is unavailable. Targets are saved for this page only.";
    });
}

function isStale(quote) {
    return Date.now() >= quote.end * 1000 + STALE_MS;
}

function showQuote(item) {
    const { quote, failed, price } = item;
    if (!quote) {
        price.textContent = failed ? "Coinbase price unavailable." : "Waiting for a price check.";
        return;
    }
    const stale = failed ? " · Stale: latest check failed" : isStale(quote) ? " · Stale" : "";
    price.textContent = `${currency.format(quote.price)} · candle closed ${candleTime.format(quote.end * 1000)}${stale}`;
}

export function setupPriceWatch() {
    const enabled = document.querySelector("#watch-enabled");
    const refreshButton = document.querySelector("#watch-refresh");
    const status = document.querySelector("#watch-status");
    if (!enabled || !refreshButton || !status) return;

    const items = [];
    for (const product of PRODUCTS) {
        const row = document.querySelector(`[data-watch-pair="${product}"]`);
        const price = row?.querySelector("[data-watch-price]");
        const upper = row?.querySelector("[data-watch-upper]");
        const lower = row?.querySelector("[data-watch-lower]");
        const save = row?.querySelector("[data-watch-save]");
        const alert = row?.querySelector("[data-watch-alert]");
        if (price && upper && lower && save && alert) {
            const item = { product, price, upper, lower, save, alert, targets: loadTargets(product) };
            items.push(item);
            setupTargets(item);
            showQuote(item);
        }
    }
    if (!items.length) return;

    let suspended = false;
    let lastAttempt = -Infinity;
    let active;
    let timer;
    let staleTimer;
    enabled.checked = false;
    enabled.disabled = refreshButton.disabled = false;
    const visible = () => !suspended && !document.hidden;

    const updateFreshness = () => {
        clearTimeout(staleTimer);
        for (const item of items) showQuote(item);
        if (!visible()) return;
        const expiry = Math.min(...items.flatMap(({ quote, failed }) =>
            quote && !failed && !isStale(quote) ? [quote.end * 1000 + STALE_MS] : []));
        if (Number.isFinite(expiry)) staleTimer = setTimeout(updateFreshness, Math.max(0, expiry - Date.now()));
    };

    const schedule = () => {
        clearTimeout(timer);
        if (enabled.checked && visible() && !active) {
            const delay = Math.max(0, lastAttempt + POLL_MS - Date.now());
            timer = setTimeout(() => void refresh(), delay);
        }
    };

    async function readQuote(item, request) {
        try {
            const response = await fetch(`/quote/${encodeURIComponent(item.product)}`, {
                signal: request.controller.signal, cache: "no-store",
            });
            if (!response.ok) throw new Error("Coinbase quote unavailable.");
            const data = await response.json();
            const quote = { end: data.end, price: Number(data.price) };
            if (!candleEnd(quote.end) || !positive(quote.price) || quote.end < (item.quote?.end ?? 0)) {
                throw new Error("Invalid or out-of-order Coinbase quote.");
            }
            if (request.controller.signal.aborted || !visible()) return false;
            item.quote = quote;
            item.failed = false;
            updateFreshness();
            if (!isStale(quote)) {
                const updated = recordTargetHits(item.targets, quote);
                if (updated !== item.targets) {
                    const saved = saveTargets(item, updated);
                    renderTargets(item);
                    if (!saved) item.alert.textContent += " Browser storage is unavailable for this trigger.";
                }
            }
            return true;
        } catch {
            if (!request.cancelled && visible()) {
                item.failed = true;
                updateFreshness();
            }
            return false;
        }
    }

    async function refresh(manual = false) {
        if (!visible() || active || (!manual && !enabled.checked)) return;
        clearTimeout(timer);
        const request = { controller: new AbortController(), manual, cancelled: false };
        active = request;
        lastAttempt = Date.now();
        refreshButton.disabled = true;
        status.textContent = "Checking Coinbase prices…";
        const timeout = setTimeout(() => request.controller.abort(), REQUEST_TIMEOUT_MS);
        try {
            const outcomes = await Promise.all(items.map((item) => readQuote(item, request)));
            if (!request.cancelled && visible()) {
                const failures = outcomes.filter((ok) => !ok).length;
                status.textContent = failures ? `Coinbase price unavailable for ${failures} of ${items.length} pairs.` :
                    enabled.checked ? "Auto watch is on." : "Price check complete.";
            }
        } finally {
            clearTimeout(timeout);
            active = undefined;
            refreshButton.disabled = false;
            schedule();
        }
    }

    const updateMonitoring = () => {
        if (active && (!visible() || (!enabled.checked && !active.manual))) {
            active.cancelled = true;
            active.controller.abort();
        }
        status.textContent = !visible() && enabled.checked ? "Auto watch pauses while this page is hidden." :
            enabled.checked ? "Auto watch is on." : "Auto watch is off.";
        updateFreshness();
        schedule();
    };

    enabled.addEventListener("change", updateMonitoring);
    refreshButton.addEventListener("click", () => void refresh(true));
    document.addEventListener("visibilitychange", updateMonitoring);
    window.addEventListener("pagehide", () => { suspended = true; updateMonitoring(); });
    window.addEventListener("pageshow", () => { suspended = false; updateMonitoring(); });
    window.addEventListener("storage", (event) => {
        const item = items.find(({ product }) => key(product) === event.key);
        if (item) {
            item.targets = loadTargets(item.product, item.targets);
            setInputs(item);
            renderTargets(item);
        }
    });
    updateMonitoring();
}
