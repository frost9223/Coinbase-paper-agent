// Keeps the Flask research session and the browser's Supabase session in step.
// No DOM at import time, so node can test it with fakes.

export const REFRESH_MS = 120000; // the server session lasts five minutes
export const SIGNOUT_COOKIE = "north_signed_out";

function post(fetchFn, path, csrf, token, redirect) {
    return fetchFn(path, {
        method: "POST", credentials: "same-origin",
        headers: token ? { Authorization: "Bearer " + token } : {},
        body: new URLSearchParams({ csrf }), redirect, cache: "no-store",
    });
}

// Ask the server to extend the session with a fresh provider token. False means it did not.
export async function refreshBridge({ client, userId, csrf, fetchFn = fetch }) {
    try {
        const { data, error } = await client.auth.getSession();
        if (error || !data?.session || data.session.user.id !== userId) return false;
        const response = await post(fetchFn, "/account/identity/refresh", csrf, data.session.access_token, "error");
        return response.status === 204;
    } catch {
        return false;
    }
}

// Refresh while the page is visible. A hidden tab lets the session lapse, so a forgotten
// tab does not keep access alive. Calls onEnded once, when a refresh fails.
export function keepBridgeFresh({
    client, userId, csrf, onEnded, fetchFn = fetch, every = REFRESH_MS,
    isVisible = () => document.visibilityState === "visible",
    // Arrow wrappers: a browser throws "Illegal invocation" if these run as methods of another object.
    timers = { set: (fn, ms) => setInterval(fn, ms), clear: (id) => clearInterval(id) },
}) {
    let stopped = false;
    let busy = false;
    let timer;
    const stop = () => { stopped = true; timers.clear(timer); };
    const tick = async () => {
        if (stopped || busy || !isVisible()) return;
        busy = true;
        try {
            if (!(await refreshBridge({ client, userId, csrf, fetchFn }))) {
                stop();
                onEnded();
            }
        } finally {
            busy = false;
        }
    };
    timer = timers.set(tick, every);
    return { tick, stop };
}

// End the server session. Follows the redirect the server answers with.
export async function endServerSession({ csrf, fetchFn = fetch }) {
    try {
        return (await post(fetchFn, "/logout", csrf, null, "follow")).ok;
    } catch {
        return false;
    }
}

// The server leaves this marker when a research session ends from its side.
// True once, and the marker is cleared. Only an exact cookie name counts.
export function takeSignOutMarker(doc) {
    const found = doc.cookie.split("; ").includes(SIGNOUT_COOKIE + "=1");
    if (found) doc.cookie = SIGNOUT_COOKIE + "=; Max-Age=0; Path=/; SameSite=Lax";
    return found;
}

const GENERIC = "Could not continue. Confirm both accounts are verified, use the matching email and password, or sign in again.";

// What to tell the person when an identity step is refused. Status 0 means no answer came back.
export function bridgeFailureMessage(action, status) {
    if (status === 429) return "Too many attempts. Try again in a few minutes.";
    if (action === "sign-up" && status === 409) {
        return "An account already exists for this email. Sign in with its North Signal password, then choose Link existing account.";
    }
    if (action === "link" && status === 403) {
        return "Could not link. Check your North Signal password, and that this sign-in uses the same email as your account. A hidden Apple email cannot be linked.";
    }
    if (action === "sign-in" && status === 403) {
        return "This sign-in is not linked to a verified research account yet. Link your existing account, or create one from this sign-in.";
    }
    return GENERIC;
}
