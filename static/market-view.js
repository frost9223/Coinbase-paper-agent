const SERIES = [
    { key: "close", color: "#eff5ff" },
    { key: "fast", color: "#78e5bd" },
    { key: "slow", color: "#ffc385" },
];
const MINUTE_MS = 60_000;
const DEFAULT_FAST = 5;
const DEFAULT_SLOW = 20;
const smaLabel = (period) => `${period}-minute SMA`;
const MINUTE_SECONDS = MINUTE_MS / 1000;
const priceFormatter = new Intl.NumberFormat(undefined, {
    style: "currency", currency: "USD", maximumFractionDigits: 2,
});
const timeFormatter = new Intl.DateTimeFormat(undefined, {
    hour: "numeric", minute: "2-digit",
});

function drawMarket(canvas, snapshot, selected, showAverages, candleMode) {
    const bounds = canvas.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(bounds.width * ratio);
    canvas.height = Math.round(bounds.height * ratio);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(ratio, ratio);

    const rows = snapshot.series;
    const hasCandle = (row) => row.open != null && row.high != null && row.low != null;
    const showCandles = candleMode && rows.some(hasCandle);
    const visibleSeries = showAverages ? SERIES : SERIES.slice(0, 1);
    const lineSeries = showCandles ? visibleSeries.slice(1) : visibleSeries;
    const values = rows.flatMap((row) => {
        const points = visibleSeries.flatMap(({ key }) => row[key] == null ? [] : [Number(row[key])]);
        if (showCandles && hasCandle(row)) points.push(Number(row.high), Number(row.low));
        return points;
    });
    const rawLow = Math.min(...values);
    const rawHigh = Math.max(...values);
    const padding = (rawHigh - rawLow) * 0.08 || rawHigh * 0.001;
    const low = Math.max(0, rawLow - padding);
    const high = rawHigh + padding;
    const top = 10;
    const volumeBottom = bounds.height - 22;
    const peakVolume = Math.max(...rows.map((row) => Number(row.volume ?? 0)));
    const volumeHeight = peakVolume > 0 ? 28 : 0;
    const bottom = volumeBottom - volumeHeight - (volumeHeight ? 5 : 0);
    const right = bounds.width - 8;

    ctx.font = "11px system-ui, sans-serif";
    const left = Math.ceil(Math.max(ctx.measureText(priceFormatter.format(low)).width,
        ctx.measureText(priceFormatter.format(high)).width)) + 9;
    if (right <= left || bottom <= top) return;

    const x = (i) => left + (i / (rows.length - 1)) * (right - left);
    const y = (price) => bottom - ((price - low) / (high - low)) * (bottom - top);
    ctx.fillStyle = "#b8c7da";
    ctx.strokeStyle = "rgba(184, 199, 218, .19)";
    ctx.lineWidth = 1;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 3; i++) {
        const value = low + (i / 3) * (high - low);
        const lineY = y(value);
        ctx.fillText(priceFormatter.format(value), left - 5, lineY);
        ctx.beginPath();
        ctx.moveTo(left, lineY);
        ctx.lineTo(right, lineY);
        ctx.stroke();
    }

    const last = rows.length - 1;
    ctx.textBaseline = "bottom";
    ctx.textAlign = "left";
    ctx.fillText(timeFormatter.format(rows[0].end * 1000), left, bounds.height);
    ctx.textAlign = "right";
    ctx.fillText(timeFormatter.format(rows[last].end * 1000), right, bounds.height);

    if (showCandles) {
        const width = Math.max(1, Math.min(8, (right - left) / rows.length * 0.75));
        rows.forEach((row, i) => {
            if (row.close == null) return;
            const close = Number(row.close);
            const center = x(i);
            if (!hasCandle(row)) {
                ctx.fillStyle = "#eff5ff";
                ctx.beginPath();
                ctx.arc(center, y(close), 1.5, 0, Math.PI * 2);
                ctx.fill();
                return;
            }
            const open = Number(row.open);
            const color = close >= open ? "#78e5bd" : "#ff9a9a";
            ctx.strokeStyle = ctx.fillStyle = color;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(center, y(Number(row.high)));
            ctx.lineTo(center, y(Number(row.low)));
            ctx.stroke();
            ctx.fillRect(center - width / 2, y(Math.max(open, close)), width,
                Math.max(1, Math.abs(y(close) - y(open))));
        });
    }

    for (const { key, color } of lineSeries) {
        let drawing = false;
        ctx.strokeStyle = color;
        ctx.lineWidth = key === "close" ? 1.8 : 1.4;
        ctx.beginPath();
        rows.forEach((row, i) => {
            if (row[key] == null) {
                drawing = false;
                return;
            }
            const method = drawing ? "lineTo" : "moveTo";
            ctx[method](x(i), y(Number(row[key])));
            drawing = true;
        });
        ctx.stroke();
    }

    if (volumeHeight) {
        ctx.fillStyle = "#b8c7da";
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        ctx.fillText("Volume", left - 5, volumeBottom - volumeHeight / 2);
        const width = Math.max(1, (right - left) / rows.length * 0.75);
        rows.forEach((row, i) => {
            const height = Number(row.volume ?? 0) / peakVolume * volumeHeight;
            if (!height) return;
            ctx.fillStyle = i === selected ? "#78e5bd" : "rgba(120, 229, 189, .42)";
            ctx.fillRect(x(i) - width / 2, volumeBottom - height, width, height);
        });
    }

    if (selected !== undefined) {
        const needle = x(selected);
        ctx.strokeStyle = "#b8c7da";
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(needle, top);
        ctx.lineTo(needle, volumeBottom);
        ctx.stroke();
        ctx.setLineDash([]);
        for (const { key, color } of visibleSeries) {
            const value = rows[selected][key];
            if (value == null) continue;
            ctx.fillStyle = color;
            ctx.beginPath();
            ctx.arc(needle, y(Number(value)), 3, 0, Math.PI * 2);
            ctx.fill();
        }
    }
    return { left, right };
}

export function setupMarketView() {
    const canvas = document.querySelector("#price-chart");
    const summary = document.querySelector("#market-summary");
    const details = document.querySelector("#market-details");
    const range = document.querySelector("#market-range");
    const stats = document.querySelector("#market-stats");
    const inspect = document.querySelector("#market-inspect");
    const averages = document.querySelector("#market-show-averages");
    const volumeSummary = document.querySelector("#market-volume");
    const health = document.querySelector("#market-health");
    const style = document.querySelector("#market-style");
    const fastLegend = document.querySelector("#market-fast-key");
    const slowLegend = document.querySelector("#market-slow-key");
    if (!canvas || !summary || !details) return async () => {};

    const inspectHint = "Tap a candle or focus the chart and use the arrow keys.";
    const percent = new Intl.NumberFormat(undefined, {
        style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero",
    });
    const format = (value) => value === null ? "unavailable" : priceFormatter.format(value);
    const volumeFormatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 8 });
    const closeTime = new Intl.DateTimeFormat(undefined, {
        month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short",
    });
    const describeHealth = (snapshot, requestedEnd = snapshot.end) => {
        const latest = snapshot.latest_close_end ??
            snapshot.series.findLast((row) => row.close !== null)?.end;
        if (!latest) return "No completed Coinbase candles are available.";
        const coverage = snapshot.stats;
        const lag = Math.max(0, Math.floor((requestedEnd - latest) / MINUTE_SECONDS));
        const parts = [`Latest completed candle ${closeTime.format(latest * 1000)}`];
        if (coverage) parts.push(`${coverage.available}/${coverage.expected} candles`);
        parts.push(lag ? `Stale by ${lag} ${lag === 1 ? "minute" : "minutes"}` : "Up to date");
        const gaps = coverage && coverage.available < coverage.expected ?
            " Missing candles leave gaps in the chart." : "";
        return `${parts.join(" · ")}.${gaps}`;
    };
    const describe = (snapshot, { close, fast, slow, end, volume, open, high, low }) => {
        const prices = style?.value === "candles" && open != null ?
            ` · Open ${format(open)} · High ${format(high)} · Low ${format(low)}` : "";
        const volumeText = volume == null ? "" :
            ` · Volume ${volumeFormatter.format(volume)} ${productInView.split("-")[0]}`;
        return `Close at ${timeFormatter.format(end * 1000)}: ${format(close)}${prices} · ` +
            `${smaLabel(snapshot.fast_period ?? DEFAULT_FAST)} ${format(fast)} · ` +
            `${smaLabel(snapshot.slow_period ?? DEFAULT_SLOW)} ${format(slow)}${volumeText}`;
    };
    let productInView;
    let rangeInView;
    let periodsInView;
    let shown;
    let selected;
    let plot;
    let revision = 0;
    const cache = new Map();
    const draw = () => {
        if (shown) {
            plot = drawMarket(canvas, shown, selected, averages?.checked ?? true, style?.value === "candles");
            const latest = shown.series.findLast((row) => row.close !== null);
            const description = describe(shown, latest);
            if (details.textContent !== description) details.textContent = description;
        }
        if (inspect) {
            const message = shown && selected !== undefined ?
                describe(shown, shown.series[selected]) : inspectHint;
            if (inspect.textContent !== message) inspect.textContent = message;
        }
    };
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(draw).observe(canvas);
    else window.addEventListener("resize", draw);

    averages?.addEventListener("change", draw);
    style?.addEventListener("change", draw);

    if (inspect) {
        canvas.tabIndex = 0;
        canvas.removeAttribute("aria-hidden");
        canvas.setAttribute("aria-describedby", "market-inspect");
        const point = (event) => {
            if (!plot || !shown) return;
            const offset = event.clientX - canvas.getBoundingClientRect().left;
            const ratio = Math.min(1, Math.max(0, (offset - plot.left) / (plot.right - plot.left)));
            const index = Math.round(ratio * (shown.series.length - 1));
            if (index === selected) return;
            selected = index;
            draw();
        };
        canvas.addEventListener("pointerdown", point);
        canvas.addEventListener("pointermove", (event) => {
            if (event.pointerType === "mouse") point(event);
        });
        canvas.addEventListener("pointerleave", () => {
            if (document.activeElement === canvas) return;
            selected = undefined;
            draw();
        });
        canvas.addEventListener("focus", () => {
            if (!shown) return;
            selected ??= shown.series.length - 1;
            draw();
        });
        canvas.addEventListener("blur", () => {
            selected = undefined;
            draw();
        });
        canvas.addEventListener("keydown", (event) => {
            if (!shown) return;
            const last = shown.series.length - 1;
            const i = selected ?? last;
            switch (event.key) {
            case "ArrowLeft": selected = Math.max(0, i - 1); break;
            case "ArrowRight": selected = Math.min(last, i + 1); break;
            case "Home": selected = 0; break;
            case "End": selected = last; break;
            case "Escape": selected = undefined; break;
            default: return;
            }
            event.preventDefault();
            draw();
        });
    }

    const refresh = async (product, { force = false, fast, slow } = {}) => {
        const requestRevision = ++revision;
        const minutes = range?.value || "60";
        const prior = product === productInView ? periodsInView : undefined;
        const fastPeriod = fast ?? prior?.fast ?? DEFAULT_FAST;
        const slowPeriod = slow ?? prior?.slow ?? DEFAULT_SLOW;
        const key = `${product}:${minutes}:${fastPeriod}:${slowPeriod}`;
        if (productInView !== product || rangeInView !== minutes ||
            prior?.fast !== fastPeriod || prior?.slow !== slowPeriod) {
            productInView = product;
            rangeInView = minutes;
            periodsInView = { fast: fastPeriod, slow: slowPeriod };
            shown = selected = plot = undefined;
            canvas.hidden = true;
            summary.textContent = "Loading Coinbase candles…";
            details.textContent = "";
            if (stats) stats.textContent = "";
            if (volumeSummary) volumeSummary.textContent = "";
            if (health) health.textContent = "Waiting for Coinbase candle data.";
            if (fastLegend) fastLegend.textContent = smaLabel(fastPeriod);
            if (slowLegend) slowLegend.textContent = smaLabel(slowPeriod);
            if (inspect) inspect.textContent = inspectHint;
        }

        try {
            const minute = Math.floor(Date.now() / MINUTE_MS);
            for (const [cachedKey, entry] of cache) {
                if (entry.minute !== minute) cache.delete(cachedKey);
            }
            let entry = cache.get(key);
            if (force || entry?.minute !== minute) {
                const query = new URLSearchParams({ minutes });
                if (fastPeriod !== DEFAULT_FAST || slowPeriod !== DEFAULT_SLOW) {
                    query.set("fast", fastPeriod);
                    query.set("slow", slowPeriod);
                }
                const url = `/market/${encodeURIComponent(product)}?${query}`;
                const promise = fetch(url, { cache: "no-store" }).then((response) => {
                    if (!response.ok) throw new Error("Market data unavailable");
                    return response.json();
                });
                entry = { minute, promise };
                cache.set(key, entry);
            }
            const snapshot = await entry.promise.catch((error) => {
                if (cache.get(key) === entry) cache.delete(key);
                throw error;
            });
            if (requestRevision !== revision) return;

            if (shown && selected !== undefined) {
                const end = shown.series[selected].end;
                const index = snapshot.series.findIndex((row) => row.end === end);
                selected = index === -1 ? undefined : index;
            }
            shown = snapshot;
            canvas.hidden = false;
            const fastLabel = smaLabel(snapshot.fast_period ?? DEFAULT_FAST);
            const effectiveSlow = snapshot.slow_period ?? DEFAULT_SLOW;
            const slowLabel = smaLabel(effectiveSlow);
            if (fastLegend) fastLegend.textContent = fastLabel;
            if (slowLegend) slowLegend.textContent = slowLabel;
            const reason = snapshot.side === "BUY" ? `${fastLabel} crossed above the ${slowLabel}.` :
                snapshot.side === "SELL" ? `${fastLabel} crossed below the ${slowLabel}.` :
                    `No crossover. The ${fastLabel} is ${snapshot.relationship} the ${slowLabel}.`;
            summary.textContent = snapshot.side ? `${snapshot.side} · ${reason}` :
                `Signal unavailable. A crossover requires ${effectiveSlow + 1} consecutive completed candles.`;
            if (stats && snapshot.stats) {
                const { high, low, change, available, expected } = snapshot.stats;
                let coverage = "";
                if (available < expected) {
                    const count = health ? "." : ` · ${available}/${expected} candles available.`;
                    coverage = `${count} Change uses the first and last available closes.`;
                }
                const move = change === null ? "unavailable" : percent.format(Number(change) / 100);
                stats.textContent = `High ${format(high)} · Low ${format(low)} · Close change ${move}${coverage}`;
            }
            if (volumeSummary && snapshot.stats?.volume != null) {
                const { volume, volume_available: available, expected } = snapshot.stats;
                const coverage = available < expected ? ` (${available}/${expected} candles)` : "";
                volumeSummary.textContent =
                    `Range volume ${volumeFormatter.format(volume)} ${product.split("-")[0]}${coverage}`;
            } else if (volumeSummary) {
                volumeSummary.textContent = "";
            }
            if (health) health.textContent = describeHealth(snapshot);
            draw();
        } catch {
            if (requestRevision !== revision) return;
            summary.textContent = shown ?
                "New chart data is unavailable. Showing the previous snapshot." :
                "Coinbase chart data is temporarily unavailable.";
            if (health) {
                const requestedEnd = Math.floor(Date.now() / MINUTE_MS) * MINUTE_SECONDS;
                health.textContent = shown ?
                    describeHealth(shown, Math.max(shown.end, requestedEnd)) :
                    "Coinbase did not return completed candles for this range.";
            }
        }
    };
    range?.addEventListener("change", () => {
        if (productInView) void refresh(productInView);
    });
    return refresh;
}
