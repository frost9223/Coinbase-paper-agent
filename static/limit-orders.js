import { executePaperTrade, SELL_PORTIONS } from "./positions.js";

export function isPendingLimitOrder(order) {
    if (!order || !Number.isFinite(order.limitPrice) || order.limitPrice <= 0 ||
        !Number.isSafeInteger(order.placedAt) || order.placedAt <= 0) return false;

    const required = ["side", "limitPrice", "placedAt", order.side === "BUY" ? "buySize" : "sellPercent"];
    if (Object.hasOwn(order, "expiresAt")) {
        if (!Number.isSafeInteger(order.expiresAt) || order.expiresAt <= order.placedAt) return false;
        required.push("expiresAt");
    }
    const keys = Object.keys(order);
    if (keys.length !== required.length || !required.every((key) => Object.hasOwn(order, key))) return false;

    return order.side === "BUY" ? Number.isFinite(order.buySize) && order.buySize >= 0.01 :
        order.side === "SELL" && SELL_PORTIONS.includes(order.sellPercent);
}

function saveLimitOrder(portfolio, { side, limitPrice, buySize, sellPercent, placedAt, expiresAt }, message) {
    if (!Number.isFinite(limitPrice) || limitPrice <= 0) {
        return { portfolio, message: "Enter a limit price greater than zero." };
    }
    // Keep the placement after any observed close and after the previous placement when editing.
    const effectivePlacement = Math.max(
        placedAt, portfolio.last?.end ?? 0, portfolio.mark?.end ?? 0, portfolio.pendingLimitOrder?.placedAt ?? 0
    );
    if (!Number.isSafeInteger(placedAt) || placedAt <= 0 ||
        (expiresAt != null && (!Number.isSafeInteger(expiresAt) || expiresAt <= effectivePlacement))) {
        return { portfolio, message: "Choose an expiration time after placement." };
    }
    const order = {
        side, limitPrice, placedAt: effectivePlacement,
        ...(side === "BUY" ? { buySize } : { sellPercent }),
        ...(expiresAt == null ? {} : { expiresAt })
    };
    if (!isPendingLimitOrder(order)) {
        return { portfolio, message: side === "BUY" ? "Enter a buy amount of at least $0.01." :
            "Choose a valid portion to sell." };
    }
    if (side === "BUY" && (portfolio.units > 0 || buySize > portfolio.cash)) {
        return { portfolio, message: portfolio.units > 0 ? "This pair already has an open paper position." :
            "The buy amount exceeds your simulated cash." };
    }
    if (side === "SELL" && portfolio.units <= 0) {
        return { portfolio, message: "There are no units to sell for this pair." };
    }
    return { portfolio: { ...portfolio, pendingLimitOrder: order }, message };
}

export function placeLimitOrder(portfolio, order) {
    if (portfolio.pendingLimitOrder) {
        return { portfolio, message: "Edit or cancel the pending limit order before placing another." };
    }
    return saveLimitOrder(portfolio, order, "Paper limit order placed.");
}

export function editLimitOrder(portfolio, order) {
    if (!portfolio.pendingLimitOrder) {
        return { portfolio, message: "There is no pending limit order to edit." };
    }
    return saveLimitOrder(portfolio, order, "Paper limit order updated.");
}

export function removeLimitOrder(portfolio) {
    if (!portfolio.pendingLimitOrder) return portfolio;
    const updated = { ...portfolio };
    delete updated.pendingLimitOrder;
    return updated;
}

export function cancelLimitOrder(portfolio) {
    const updated = removeLimitOrder(portfolio);
    return { portfolio: updated, message: updated === portfolio ? "There is no pending limit order." :
        "Paper limit order canceled." };
}

export function checkLimitOrder(portfolio, candle) {
    const order = portfolio.pendingLimitOrder;
    if (!order || candle.end <= order.placedAt) return { portfolio, filled: false, expired: false };
    if (order.expiresAt !== undefined && candle.end >= order.expiresAt) {
        return { portfolio: removeLimitOrder(portfolio), filled: false, expired: true };
    }

    const eligiblePrice = order.side === "BUY" ? candle.price <= order.limitPrice :
        candle.price >= order.limitPrice;
    if (!eligiblePrice) return { portfolio, filled: false, expired: false };

    const updated = executePaperTrade(portfolio, candle, order.side, "Limit order", order.buySize, order.sellPercent);
    if (updated === portfolio) return { portfolio, filled: false, expired: false };
    return { portfolio: removeLimitOrder(updated), filled: true, expired: false };
}
