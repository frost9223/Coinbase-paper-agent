import {
    estimateManualTrade, executePaperTrade, openEntry, openPositionStats, positionProfitLoss, strategyEntryBlock, trackTrailingStop
} from "./positions.js";
import { setupPortfolioView } from "./portfolio-view.js";
import { setupMarketView } from "./market-view.js";
import { setupPortfolioBackup } from "./portfolio-backup.js";
import { setupPaperAccount } from "./paper-account.js?v=5";
import { setupWakeLock } from "./wake-lock.js";
import { setupPriceWatch } from "./price-watch.js";
import { cancelLimitOrder, checkLimitOrder, editLimitOrder, placeLimitOrder, removeLimitOrder } from "./limit-orders.js";
const BUY_SIZE = 10;
const STARTING_CASH = 1000;
const AUTO_INTERVAL = 30_000;

export function newPortfolio() {
    return { cash: STARTING_CASH, units: 0, last: null, trades: [] };
}

function recordEquity(portfolio) {
    const { end, price } = portfolio.mark;
    const point = { end, equity: portfolio.cash + portfolio.units * price };
    const history = portfolio.equityHistory ?? [];
    const earlier = history.at(-1)?.end === end ? history.slice(0, -1) : history;
    return { ...portfolio, equityHistory: [...earlier.slice(-719), point] };
}

function recordExternalFill(marked, candle, side, source, buySize) {
    const result = executePaperTrade(marked, candle, side, source, buySize);
    return recordEquity(result === marked ? marked : removeLimitOrder(result));
}

export function applySignal(portfolio, { signalAvailable = true, ...candle }) {
    const lastMark = portfolio.mark ?? portfolio.last;
    if (candle.end <= (portfolio.last?.end ?? 0) || candle.end < (lastMark?.end ?? 0) ||
        (!signalAvailable && candle.end === lastMark?.end)) return portfolio;

    const trailing = trackTrailingStop(portfolio, candle);
    const marked = { ...trailing.portfolio, mark: candle };
    if (signalAvailable) marked.last = candle;
    const previousFill = portfolio.trades.at(-1);
    if (previousFill?.end === candle.end && previousFill.source !== "Manual") {
        return recordEquity(marked);
    }

    const entry = openEntry(portfolio);
    const rules = portfolio.exitRules;
    if (entry?.side === "BUY" && candle.end > entry.end && rules) {
        const change = (candle.price - entry.price) / entry.price * 100;
        const tolerance = 1e-9; // Avoid missing an exact threshold due to floating-point rounding.
        if (rules.stopLoss !== null && change <= -rules.stopLoss + tolerance) {
            return recordExternalFill(marked, candle, "SELL", "Stop loss");
        }
        if (rules.takeProfit !== null && change >= rules.takeProfit - tolerance) {
            return recordExternalFill(marked, candle, "SELL", "Take profit");
        }
    }
    if (trailing.triggered) {
        return recordExternalFill(marked, candle, "SELL", "Trailing stop");
    }
    const limit = checkLimitOrder(marked, candle);
    if (limit.filled) return recordEquity(limit.portfolio);
    if (!signalAvailable || rules?.strategyEnabled === false ||
        strategyEntryBlock(limit.portfolio, candle, STARTING_CASH)) return recordEquity(limit.portfolio);
    return recordExternalFill(limit.portfolio, candle, candle.side, "Strategy", rules?.strategyBuySize ?? BUY_SIZE);
}

export function applyManualTrade(portfolio, { end, price, side }, action, buySize = BUY_SIZE, sellPercent = 100) {
    const candle = { end, price, side };
    if (action === "BUY" && (!Number.isFinite(buySize) || buySize < 0.01)) {
        return { portfolio, message: "Enter a buy amount of at least $0.01." };
    }
    const mark = portfolio.mark ?? portfolio.last;
    if (mark && candle.end < mark.end) {
        return { portfolio, message: "A newer candle is already saved. Try again." };
    }
    const updated = executePaperTrade(portfolio, candle, action, "Manual", buySize, sellPercent);
    if (updated === portfolio) {
        const message = action === "SELL" ? "There are no units to sell for this pair." :
            portfolio.units > 0 ? "This pair already has an open paper position." :
                "The buy amount exceeds your simulated cash.";
        return { portfolio: recordEquity({ ...portfolio, mark: candle }), message };
    }
    return { portfolio: recordEquity({ ...removeLimitOrder(updated), mark: candle }),
        message: action === "BUY" ? "Paper buy filled." : "Paper sell filled." };
}

function openLedger() {
    return new Promise((resolve, reject) => {
        const opening = indexedDB.open("coinbase-paper", 1);
        opening.onupgradeneeded = () => opening.result.createObjectStore("portfolios");
        opening.onsuccess = () => resolve(opening.result);
        opening.onerror = () => reject(opening.error);
    });
}

function sameLimitOrder(a, b) {
    return a && b && a.side === b.side && a.placedAt === b.placedAt &&
        a.limitPrice === b.limitPrice && a.buySize === b.buySize &&
        a.sellPercent === b.sellPercent && a.expiresAt === b.expiresAt;
}

function strategyPeriods(portfolio) {
    return { fast: portfolio?.exitRules?.fastPeriod ?? 5, slow: portfolio?.exitRules?.slowPeriod ?? 20 };
}

function samePeriods(a, b) {
    return a.fast === b.fast && a.slow === b.slow;
}

function changePortfolio(portfolio, { candle, action, buySize, sellPercent, exitRules, order, expectedOrder, requestedPeriods }) {
    let result = { portfolio };
    if (action === "QUEUE") {
        result = placeLimitOrder(portfolio, order);
    } else if (action === "EDIT" || action === "CANCEL") {
        if (sameLimitOrder(expectedOrder, portfolio.pendingLimitOrder)) {
            result = action === "EDIT" ? editLimitOrder(portfolio, order) : cancelLimitOrder(portfolio);
        } else {
            result.message = "The pending order changed. Review it before trying again.";
        }
    } else if (exitRules) {
        let configured = { ...portfolio, exitRules };
        if (!samePeriods(strategyPeriods(portfolio), strategyPeriods(configured))) {
            const mark = portfolio.mark ?? portfolio.last;
            configured = { ...configured, last: null, ...(mark ? { mark } : {}) };
        }
        result = { portfolio: configured, message: "Paper strategy settings saved." };
    } else if (requestedPeriods && !samePeriods(requestedPeriods, strategyPeriods(portfolio))) {
        result.message = "Strategy settings changed. Run another paper check.";
    } else if (candle) {
        if (action === "CHECK") {
            const updated = applySignal(portfolio, candle);
            const fill = updated.trades.length > portfolio.trades.length ? updated.trades.at(-1) : undefined;
            let message;
            if (fill) message = fill.source === "Strategy" ?
                `Strategy ${fill.side.toLowerCase()} filled.` : `${fill.source} filled.`;
            else if (updated !== portfolio && portfolio.exitRules?.strategyEnabled !== false &&
                candle.signalAvailable !== false && candle.side === "BUY" && portfolio.units === 0) {
                message = strategyEntryBlock(portfolio, candle, STARTING_CASH);
                if (!message && portfolio.cash < (portfolio.exitRules?.strategyBuySize ?? BUY_SIZE)) {
                    message = "Strategy buy skipped because the amount exceeds your simulated cash.";
                }
            }
            const expiry = portfolio.pendingLimitOrder?.expiresAt;
            if (expiry && candle.end >= expiry && !updated.pendingLimitOrder) {
                message = message ? `Limit order expired. ${message}` : "Limit order expired.";
            }
            if (!message && candle.signalAvailable === false) {
                message = "Price checked. Crossover signal unavailable.";
            }
            result = { portfolio: updated, message };
        } else {
            result = applyManualTrade(portfolio, candle, action, buySize, sellPercent);
        }
    }
    return result;
}

function portfolioFor(database, cloud, product, options = {}) {
    const { candle, action, exitRules, order } = options;
    const writing = candle || exitRules || order || action === "CANCEL";
    if (cloud) {
        if (!writing) return cloud.read().then((portfolios) => ({ portfolio: portfolios[product] ?? newPortfolio() }));
        return cloud.save((portfolios) => {
            const portfolio = portfolios[product] ?? newPortfolio();
            const result = changePortfolio(portfolio, options);
            const next = result.portfolio === portfolio ? portfolios : { ...portfolios, [product]: result.portfolio };
            return { next, result };
        });
    }

    return new Promise((resolve, reject) => {
        const transaction = database.transaction("portfolios", writing ? "readwrite" : "readonly");
        const store = transaction.objectStore("portfolios");
        const reading = store.get(product);
        let result;
        reading.onsuccess = () => {
            const portfolio = reading.result ?? newPortfolio();
            result = changePortfolio(portfolio, options);
            if (result.portfolio !== portfolio) store.put(result.portfolio, product);
        };
        transaction.oncomplete = () => resolve(result);
        transaction.onabort = () => reject(transaction.error);
    });
}

function parseBuySize(value) {
    const input = value.trim();
    const amount = Number(input);
    if (/^\d+(?:\.\d{1,2})?$/.test(input) && Number.isFinite(amount) && amount >= 0.01) {
        return amount;
    }
    return undefined;
}

async function fetchCandle(product, action, signal, periods) {
    const route = action === "CHECK" ? "signal" : "quote";
    const path = encodeURIComponent(product);
    const query = periods && !samePeriods(periods, strategyPeriods()) ?
        `?fast=${periods.fast}&slow=${periods.slow}` : "";
    const request = new AbortController();
    const cancel = () => request.abort();
    if (signal?.aborted) cancel();
    else signal?.addEventListener("abort", cancel, { once: true });
    let timedOut = false;
    const timeout = setTimeout(() => {
        timedOut = true;
        request.abort();
    }, 25_000);
    try {
        let response = await fetch(`/${route}/${path}${query}`, { signal: request.signal });
        const priceOnly = action === "CHECK" && response.status === 503;
        if (priceOnly) response = await fetch(`/quote/${path}`, { signal: request.signal });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Market data unavailable.");
        return { ...data, price: Number(data.price), signalAvailable: !priceOnly };
    } catch (error) {
        if (timedOut) throw new Error("Coinbase data request timed out. Try again.");
        throw error;
    } finally {
        clearTimeout(timeout);
        signal?.removeEventListener("abort", cancel);
    }
}

function rememberSelection(select) {
    const key = `coinbase-paper.${select.id}`;
    try {
        const saved = localStorage.getItem(key);
        if (Array.from(select.options).some((option) => option.value === saved)) select.value = saved;
        select.addEventListener("change", () => {
            try { localStorage.setItem(key, select.value); } catch { /* Storage is optional. */ }
        });
    } catch { /* Storage is optional. */ }
}

async function setup() {
    const form = document.querySelector("#paper-check");
    const pair = form.elements.product;
    const amount = form.elements.buyAmount;
    const sellPortion = form.elements.sellPortion;
    const buttons = form.querySelectorAll("button");
    const limitForm = document.querySelector("#limit-order");
    const limitFields = limitForm.querySelector("fieldset");
    const cancelLimit = document.querySelector("#cancel-limit");
    const editLimit = document.querySelector("#edit-limit");
    const discardEdit = document.querySelector("#discard-limit-edit");
    let editingOrder;
    const queueLimit = document.querySelector("#queue-limit");
    const limitStatus = document.querySelector("#limit-status");
    const updateLimitControls = () => {
        const buy = limitForm.elements.side.value === "BUY";
        document.querySelector("#limit-buy-fields").hidden = !buy;
        document.querySelector("#limit-sell-fields").hidden = buy;
        limitForm.elements.buySize.disabled = !buy;
        limitForm.elements.sellPercent.disabled = buy;
    };
    const rulesForm = document.querySelector("#exit-rules");
    const rulesFields = rulesForm?.querySelector("fieldset");
    const loadOther = document.querySelector("#load-other-settings");
    const settingsStatus = document.querySelector("#settings-status");
    const settingsLink = document.querySelector("#backtest-settings-link");
    const settingsNote = document.querySelector("#backtest-settings-note");
    const backtestPath = settingsLink.getAttribute("href");
    const fillSettingsForm = (portfolio) => {
        const { fast, slow } = strategyPeriods(portfolio);
        const rules = portfolio.exitRules ?? {};
        const fields = rulesForm.elements;
        fields.fastPeriod.value = fast;
        fields.slowPeriod.value = slow;
        fields.stopLoss.value = rules.stopLoss ?? "";
        fields.takeProfit.value = rules.takeProfit ?? "";
        fields.trailingStop.value = rules.trailingStop ?? "";
        fields.cooldownMinutes.value = rules.cooldownMinutes ?? "";
        fields.maxLossPercent.value = rules.maxLossPercent ?? "";
        fields.strategyEnabled.checked = rules.strategyEnabled !== false;
        fields.strategyBuySize.value = (rules.strategyBuySize ?? BUY_SIZE).toFixed(2);
    };
    const linkSavedSettings = (product, portfolio) => {
        const { fast, slow } = strategyPeriods(portfolio);
        const rules = portfolio.exitRules ?? {};
        const budget = rules.strategyBuySize ?? BUY_SIZE;
        const params = new URLSearchParams({ product, budget, fast_period: fast, slow_period: slow });
        for (const [name, value] of [
            ["stop_loss", rules.stopLoss], ["take_profit", rules.takeProfit],
            ["trailing_stop", rules.trailingStop], ["cooldown_minutes", rules.cooldownMinutes],
            ["max_loss_percent", rules.maxLossPercent]
        ]) {
            if (value != null) params.set(name, value);
        }
        settingsLink.href = `${backtestPath}?${params}`;
        settingsNote.hidden = budget <= STARTING_CASH;
    };
    const auto = document.querySelector("#auto-check");
    const autoScope = document.querySelector("#auto-scope");
    const sessionStatus = document.querySelector("#auto-session-status");
    const updateWakeLock = setupWakeLock();
    const clockTime = new Intl.DateTimeFormat(undefined, { timeStyle: "medium" });
    for (const select of [pair, document.querySelector("#market-range"), document.querySelector("#market-style")]) {
        rememberSelection(select);
    }
    const products = [...pair.options].map(({ value }) => value);
    auto.checked = false;
    autoScope.value = "selected";
    const status = document.querySelector("#status");
    const currency = new Intl.NumberFormat(undefined, { style: "currency", currency: "USD" });
    const renderPortfolioView = setupPortfolioView();
    const refreshMarket = setupMarketView();
    const refreshChart = document.querySelector("#refresh-market");
    const signedCurrency = new Intl.NumberFormat(undefined, {
        style: "currency", currency: "USD", signDisplay: "exceptZero"
    });
    const estimate = document.querySelector("#order-estimate");
    let displayedPortfolio;
    const showEstimate = () => {
        const portfolio = displayedPortfolio;
        const price = (portfolio?.mark ?? portfolio?.last)?.price;
        if (!price) {
            estimate.textContent = "Run a paper check to see an estimate based on the latest checked close.";
            return;
        }

        const side = portfolio.units > 0 ? "SELL" : "BUY";
        const size = parseBuySize(amount.value);
        const quote = estimateManualTrade(portfolio, price, side, size, Number(sellPortion.value));
        if (!quote) {
            estimate.textContent = "Enter a buy amount within your available paper cash to see an estimate.";
            return;
        }

        const cash = currency.format(Math.abs(quote.cashChange));
        const fee = currency.format(quote.fee);
        estimate.textContent = `Estimated ${side.toLowerCase()} at the last checked close · ${quote.units.toFixed(8)} units · ${cash} ${side === "BUY" ? "total" : "net proceeds"} · ${fee} fee. A new candle can change the fill.`;
    };
    const render = (product, portfolio) => {
        displayedPortfolio = portfolio;
        linkSavedSettings(product, portfolio);
        const { cash, units, last, mark = last } = portfolio;
        document.querySelector("#signal").textContent = last?.end === mark?.end ? last?.side ?? "—" : "—";
        const pending = portfolio.pendingLimitOrder;
        if (pending) {
            const magnitude = pending.side === "BUY" ? currency.format(pending.buySize) : `${pending.sellPercent}%`;
            const relation = pending.side === "BUY" ? "at or below" : "at or above";
            const expiry = pending.expiresAt ?
                ` Expires ${new Date(pending.expiresAt * 1000).toLocaleString()}.` : "";
            document.querySelector("#pending-limit").textContent =
                `${pending.side} ${magnitude} · waiting for a later close ${relation} ${currency.format(pending.limitPrice)}.${expiry}`;
        } else {
            document.querySelector("#pending-limit").textContent = "No limit order queued for this pair.";
        }
        if (editingOrder && !sameLimitOrder(editingOrder, pending)) resetLimitForm();
        cancelLimit.hidden = !pending;
        editLimit.hidden = !pending || Boolean(editingOrder);
        document.querySelector("#price").textContent = mark ? currency.format(mark.price) : "—";
        document.querySelector("#cash").textContent = currency.format(cash);
        document.querySelector("#units").textContent = units.toFixed(8);
        const { equity, total, realized, unrealized } = positionProfitLoss(portfolio, mark?.price, STARTING_CASH);
        document.querySelector("#candle-end").textContent = mark ?
            new Date(mark.end * 1000).toLocaleString() : "—";
        document.querySelector("#equity").textContent = currency.format(equity);
        document.querySelector("#profit-loss").textContent = signedCurrency.format(total);
        document.querySelector("#realized").textContent = signedCurrency.format(realized);
        document.querySelector("#unrealized").textContent = signedCurrency.format(unrealized);
        const position = openPositionStats(portfolio);
        const trail = portfolio.exitRules?.trailingStop;
        const peak = portfolio.trailingPeak ?? position?.entryPrice;
        document.querySelector("#position-trailing").textContent = position && trail && peak ?
            currency.format(peak * (1 - trail / 100)) : "—";
        document.querySelector("#position-entry").textContent = position ? currency.format(position.entryPrice) : "—";
        document.querySelector("#position-basis").textContent = position ? currency.format(position.costBasis) : "—";
        document.querySelector("#position-break-even").textContent = position ? currency.format(position.breakEvenPrice) : "—";
        renderPortfolioView(product, portfolio);
        showEstimate();
    };

    function resetLimitForm() {
        editingOrder = undefined;
        limitForm.reset();
        updateLimitControls();
        queueLimit.textContent = "Queue paper limit";
        discardEdit.hidden = true;
    }

    try {
        const cloud = await setupPaperAccount(products);
        const database = cloud ? null : await openLedger();
        const getPortfolio = (product, options) => portfolioFor(database, cloud, product, options);
        let activeRun;
        let restoring = false;
        let automaticRequest;
        let timer;
        let nextCheck;
        let lastCompleted;
        let completed = 0;
        let unavailable = 0;
        const showAutoStatus = () => {
            if (!auto.checked) {
                sessionStatus.textContent = "Auto checks are off.";
            } else if (document.hidden) {
                sessionStatus.textContent = "Auto checks paused while the page is hidden.";
            } else {
                const next = nextCheck ? `Next scheduled check ${clockTime.format(nextCheck)}.` : "Waiting for the next check.";
                const last = lastCompleted ? ` Last finished ${clockTime.format(lastCompleted)}.` : "";
                const errors = unavailable ? ` ${unavailable} with unavailable data.` : "";
                sessionStatus.textContent = `${next}${last} ${completed} finished.${errors}`;
            }
        };
        const refreshPairSummaries = async () => {
            const saved = cloud ? await cloud.read() : null;
            const portfolios = saved ? products.map((product) => saved[product] ?? newPortfolio()) :
                (await Promise.all(products.map((product) => getPortfolio(product)))).map(({ portfolio }) => portfolio);
            portfolios.forEach((portfolio, i) => {
                const mark = portfolio.mark ?? portfolio.last;
                const { equity, total } = positionProfitLoss(portfolio, mark?.price, STARTING_CASH);
                document.querySelector(`[data-pair-summary="${products[i]}"] .pair-value`).textContent =
                    `${currency.format(equity)} · ${signedCurrency.format(total)} P/L`;
            });
        };
        const setDisabled = (disabled) => {
            pair.disabled = sellPortion.disabled = amount.disabled = limitFields.disabled = disabled;
            const hasOrder = Boolean(displayedPortfolio?.pendingLimitOrder);
            cancelLimit.disabled = editLimit.disabled = disabled || !hasOrder;
            queueLimit.disabled = disabled || (hasOrder && !editingOrder);
            if (rulesFields) rulesFields.disabled = disabled;
            for (const button of buttons) button.disabled = disabled;
        };
        const run = async (action, automatic = false, { exitRules, order, expectedOrder } = {}) => {
            if (activeRun || restoring) return;
            let checkUnavailable = false;
            const both = action === "CHECK_ALL" || (automatic && autoScope.value === "all");
            if (action === "CHECK_ALL") action = "CHECK";
            const buySize = action === "BUY" ? parseBuySize(amount.value) : undefined;
            if (action === "BUY" && buySize === undefined) {
                status.textContent = "Enter a USD amount of at least $0.01, with up to two decimal places.";
                amount.focus();
                return;
            }
            let finish;
            activeRun = new Promise((resolve) => { finish = resolve; });
            const controller = automatic ? new AbortController() : undefined;
            if (automatic) automaticRequest = controller;
            const product = pair.value;
            const sellPercent = Number(sellPortion.value);
            setDisabled(true);
            const marketAction = action === "CHECK" || action === "BUY" || action === "SELL";
            const limitAction = action === "QUEUE" || action === "EDIT" || action === "CANCEL";
            if (!limitAction) status.textContent = marketAction ? "Checking Coinbase…" : "";
            try {
                if (action === "COPY_SETTINGS") {
                    const source = products.find((candidate) => candidate !== product);
                    if (!source) return;
                    const { portfolio } = await getPortfolio(source);
                    fillSettingsForm(portfolio);
                    settingsStatus.textContent = `Loaded ${source} settings. Save to apply them to ${product}.`;
                    return;
                }
                const check = async (target) => {
                    const requestedPeriods = action === "CHECK" ?
                        strategyPeriods((await getPortfolio(target)).portfolio) : undefined;
                    const candle = marketAction ?
                        await fetchCandle(target, action, controller?.signal, requestedPeriods) : undefined;
                    if (controller?.signal.aborted) return;
                    return getPortfolio(target, {
                        candle, action, buySize, sellPercent, exitRules, order, expectedOrder, requestedPeriods
                    });
                };
                if (both) {
                    const results = await Promise.allSettled(products.map(check));
                    if (controller?.signal.aborted) return;
                    checkUnavailable = results.some((result) => result.status === "rejected");
                    results.forEach((result, i) => {
                        if (result.status === "fulfilled" && result.value && products[i] === product) {
                            render(product, result.value.portfolio);
                        }
                    });
                    status.textContent = results.map((result, i) => `${products[i]} · ${result.status === "fulfilled" ?
                        result.value?.message ?? "checked" : "check unavailable"}`).join("  |  ");
                    void refreshMarket(product, strategyPeriods(displayedPortfolio));
                    await refreshPairSummaries();
                    return;
                }

                const result = await check(product);
                if (!result || controller?.signal.aborted) return;
                if (rulesForm && !action) {
                    fillSettingsForm(result.portfolio);
                    settingsStatus.textContent = "";
                    sellPortion.value = "100";
                    resetLimitForm();
                    limitStatus.textContent = "";
                }
                render(product, result.portfolio);
                if (marketAction || !action || exitRules) void refreshMarket(product, strategyPeriods(result.portfolio));
                if (limitAction) {
                    limitStatus.textContent = result.message ?? "";
                } else if (exitRules) {
                    settingsStatus.textContent = result.message ?? "";
                } else {
                    status.textContent = result.message ?? (action ? "Paper check complete." : "");
                    if (marketAction) limitStatus.textContent = "";
                }
                await refreshPairSummaries();
            } catch (error) {
                if (controller?.signal.aborted) {
                    status.textContent = "";
                    return;
                }
                checkUnavailable = true;
                const feedback = limitAction ? limitStatus : exitRules || action === "COPY_SETTINGS" ? settingsStatus : status;
                feedback.textContent = error instanceof TypeError ? "Check your connection and try again." :
                    error?.message || "The paper portfolio could not be saved.";
            } finally {
                activeRun = undefined;
                if (automatic) {
                    automaticRequest = undefined;
                    if (!controller.signal.aborted) {
                        completed += 1;
                        if (checkUnavailable) unavailable += 1;
                        lastCompleted = Date.now();
                    }
                    showAutoStatus();
                }
                if (!restoring) setDisabled(false);
                finish();
            }
        };
        const updateAuto = () => {
            clearInterval(timer);
            const running = auto.checked && !document.hidden;
            updateWakeLock(running);
            if (!running) {
                nextCheck = undefined;
                automaticRequest?.abort();
                showAutoStatus();
                return;
            }
            const tick = () => {
                nextCheck = Date.now() + AUTO_INTERVAL;
                showAutoStatus();
                void run("CHECK", true);
            };
            tick();
            timer = setInterval(tick, AUTO_INTERVAL);
        };
        await run(false);
        setupPortfolioBackup(database, cloud, products, () => run(false), async () => {
            restoring = true;
            auto.checked = false;
            auto.disabled = autoScope.disabled = true;
            updateAuto();
            setDisabled(true);
            await activeRun;
            return () => {
                restoring = false;
                auto.disabled = autoScope.disabled = false;
                setDisabled(false);
            };
        });
        auto.disabled = autoScope.disabled = refreshChart.disabled = false;
        refreshChart.addEventListener("click", async () => {
            refreshChart.disabled = true;
            try { await refreshMarket(pair.value, { ...strategyPeriods(displayedPortfolio), force: true }); }
            finally { refreshChart.disabled = false; }
        });
        amount.addEventListener("input", showEstimate);
        sellPortion.addEventListener("change", showEstimate);
        auto.addEventListener("change", () => {
            if (auto.checked) {
                completed = 0;
                unavailable = 0;
                lastCompleted = undefined;
            }
            updateAuto();
        });
        autoScope.addEventListener("change", updateAuto);
        document.addEventListener("visibilitychange", updateAuto);
        pair.addEventListener("change", async () => {
            await run(false);
            updateAuto();
        });
        limitForm.elements.side.addEventListener("change", updateLimitControls);
        limitForm.addEventListener("submit", (event) => {
            event.preventDefault();
            const { side, limitPrice, buySize, sellPercent, duration } = limitForm.elements;
            const placedAt = Math.floor(Date.now() / 1000);
            void run(editingOrder ? "EDIT" : "QUEUE", false, {
                expectedOrder: editingOrder,
                order: {
                    side: side.value,
                    limitPrice: limitPrice.valueAsNumber,
                    buySize: buySize.valueAsNumber,
                    sellPercent: Number(sellPercent.value),
                    placedAt,
                    expiresAt: Number(duration.value) ? placedAt + Number(duration.value) : null
                }
            });
        });
        cancelLimit.addEventListener("click", () => {
            void run("CANCEL", false, { expectedOrder: displayedPortfolio.pendingLimitOrder });
        });
        editLimit.addEventListener("click", () => {
            editingOrder = displayedPortfolio.pendingLimitOrder;
            if (!editingOrder) return;
            const { side, limitPrice, buySize, sellPercent, duration } = limitForm.elements;
            side.value = editingOrder.side;
            limitPrice.value = editingOrder.limitPrice;
            buySize.value = editingOrder.buySize ?? BUY_SIZE;
            sellPercent.value = editingOrder.sellPercent ?? 100;
            const seconds = editingOrder.expiresAt ? editingOrder.expiresAt - editingOrder.placedAt : 0;
            duration.value = [900, 3600, 14400].includes(seconds) ? seconds : 0;
            updateLimitControls();
            limitForm.closest("details").open = true;
            queueLimit.textContent = "Save limit changes";
            discardEdit.hidden = false;
            editLimit.hidden = true;
            queueLimit.disabled = false;
            limitStatus.textContent = "";
            limitPrice.focus();
        });
        discardEdit.addEventListener("click", () => {
            resetLimitForm();
            editLimit.hidden = false;
            queueLimit.disabled = true;
            limitStatus.textContent = "";
            editLimit.focus();
        });
        loadOther.addEventListener("click", () => { void run("COPY_SETTINGS"); });
        rulesForm?.addEventListener("submit", (event) => {
            event.preventDefault();
            const {
                stopLoss, takeProfit, trailingStop, strategyBuySize, strategyEnabled,
                cooldownMinutes, maxLossPercent, fastPeriod, slowPeriod
            } = rulesForm.elements;
            if (fastPeriod.valueAsNumber >= slowPeriod.valueAsNumber) {
                settingsStatus.textContent = "The slow SMA period must be longer than the fast SMA period.";
                slowPeriod.focus();
                return;
            }
            run("SAVE", false, { exitRules: {
                fastPeriod: fastPeriod.valueAsNumber,
                slowPeriod: slowPeriod.valueAsNumber,
                stopLoss: stopLoss.value === "" ? null : stopLoss.valueAsNumber,
                takeProfit: takeProfit.value === "" ? null : takeProfit.valueAsNumber,
                trailingStop: trailingStop.value === "" ? null : trailingStop.valueAsNumber,
                cooldownMinutes: cooldownMinutes.value === "" ? null : cooldownMinutes.valueAsNumber,
                maxLossPercent: maxLossPercent.value === "" ? null : maxLossPercent.valueAsNumber,
                strategyEnabled: strategyEnabled.checked,
                strategyBuySize: strategyBuySize.valueAsNumber
            } });
        });
        form.addEventListener("submit", (event) => {
            event.preventDefault();
            run(event.submitter?.value || "CHECK");
        });
    } catch {
        status.textContent = "Browser storage is unavailable. Allow site storage and reload.";
    }
}

if (typeof document !== "undefined") {
    setup();
    setupPriceWatch();
}
