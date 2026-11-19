import { executePaperTrade, SELL_PORTIONS } from "./positions.js";

export function isPendingLimitOrder(order) {
    if (!order || !Number.isFinite(order.limitPrice) || order.limitPrice <= 0 ||
        !Number.isSafeInteger(order.placedAt) || order.placedAt <= 0) return false;

    const required = ["side", "limitPrice", "placedAt", order.side === "BUY" ? "buySize" : "sellPercent"];
    const keys = Object.keys(order);
    if (keys.length !== required.length || !required.every((key) => Object.hasOwn(order, key))) return false;

    return order.side === "BUY" ? Number.isFinite(order.buySize) && order.buySize >= 0.01 :
        order.side === "SELL" && SELL_PORTIONS.includes(order.sellPercent);
}

export function placeLimitOrder(portfolio, { side, limitPrice, buySize, sellPercent, placedAt }) {
    if (portfolio.pendingLimitOrder) {
        return { portfolio, message: "Cancel the pending limit order before placing another." };
    }
    if (!Number.isFinite(limitPrice) || limitPrice <= 0) {
        return { portfolio, message: "Enter a limit price greater than zero." };
    }
    // Use the latest observed close if the browser clock is behind market data.
    const order = {
        side, limitPrice,
        placedAt: Math.max(placedAt, portfolio.last?.end ?? 0, portfolio.mark?.end ?? 0),
        ...(side === "BUY" ? { buySize } : { sellPercent })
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
    return { portfolio: { ...portfolio, pendingLimitOrder: order }, message: "Paper limit order placed." };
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
    if (!order || candle.end <= order.placedAt) return { portfolio, filled: false };

    const eligiblePrice = order.side === "BUY" ? candle.price <= order.limitPrice :
        candle.price >= order.limitPrice;
    if (!eligiblePrice) return { portfolio, filled: false };

    const updated = executePaperTrade(portfolio, candle, order.side, "Limit order", order.buySize, order.sellPercent);
    if (updated === portfolio) return { portfolio, filled: false };
    return { portfolio: removeLimitOrder(updated), filled: true };
}
