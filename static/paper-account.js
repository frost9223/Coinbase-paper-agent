import { bridgeFailureMessage, endServerSession, keepBridgeFresh, takeSignOutMarker } from "./bridge-session.js?v=3";

const TABLE = "paper_portfolios";

export function cloudPortfolios(client, userId, products) {
    const rows = () => client.from(TABLE);
    const readRow = async () => {
        const { data, error } = await rows().select("portfolios,revision").eq("user_id", userId).maybeSingle();
        if (error) throw new Error("Could not load your saved paper portfolio. Try again.");
        return data;
    };

    const save = async (edit) => {
        for (let attempt = 0; attempt < 4; attempt++) {
            const row = await readRow();
            const portfolios = row?.portfolios ?? {};
            const { next, result } = edit(portfolios);
            if (next === portfolios) return result;

            const { data, error } = row
                ? await rows().update({ portfolios: next, revision: row.revision + 1 })
                    .eq("user_id", userId).eq("revision", row.revision).select("revision").maybeSingle()
                : await rows().insert({ user_id: userId, portfolios: next }).select("revision").single();

            if (!row && error?.code === "23505") continue;
            if (error) throw new Error("Could not confirm the account save. Reload and check your history before retrying.");
            if (data) return result;
        }
        throw new Error("Your portfolio changed on another device. Try again.");
    };

    return {
        async read() {
            const portfolios = (await readRow())?.portfolios ?? {};
            return Object.fromEntries(products.map((product) => [product, portfolios[product] ?? null]));
        },
        save,
        replace(portfolios) {
            return save(() => ({ next: portfolios }));
        }
    };
}

// Without a simulator, keep only sign-in, linked sessions and sign-out active.
export async function setupPaperAccount(products = null) {
    const panel = document.querySelector("#paper-account");
    if (!panel) return null;

    const status = panel.querySelector("[role=status]");
    const form = panel.querySelector("form");
    const emailField = form.elements.email;
    const signOut = panel.querySelector("#paper-sign-out");
    const bridge = panel.querySelector("#paper-identity-bridge");
    const apple = panel.querySelector("#paper-apple");
    const callback = new URLSearchParams(location.search).has("code") ||
        new URLSearchParams(location.hash.slice(1)).has("error_code");
    let client;
    let session;
    try {
        client = globalThis.supabase.createClient(panel.dataset.url, panel.dataset.key, {
            auth: { flowType: "pkce" }
        });
        const response = await client.auth.getSession();
        if (response.error) throw response.error;
        session = response.data.session;
        // The server ended a research session that began with this sign-in: end this side too.
        // Always take the marker, so one left behind by a sign-out from this side cannot
        // sign out a later sign-in.
        const marked = takeSignOutMarker(document);
        if (session && marked) {
            const { error } = await client.auth.signOut({ scope: "local" });
            if (error) throw error;
            session = null;
        }
    } catch {
        status.textContent = products
            ? "Account sign-in is unavailable. You can practice in this browser."
            : "Account sign-in is unavailable. Try again later.";
        return null;
    }

    const user = session?.user;
    let leaving = false;
    client.auth.onAuthStateChange((event, next) => {
        if (leaving) return;
        // Signed out from this side (another tab, another page, a revoked session):
        // end the server session too, so neither side stays signed in.
        if (event === "SIGNED_OUT" && bridge?.dataset.active === "1") {
            leaving = true;
            void endServerSession({ csrf: bridge.dataset.csrf }).finally(() => location.reload());
            return;
        }
        if (event !== "INITIAL_SESSION" && next?.user?.id !== user?.id) location.reload();
    });

    if (user) {
        panel.querySelector("summary").textContent = "Paper portfolio account";
        panel.open = true;
        status.textContent = `Signed in as ${user.email}.`;
        if (products) {
            status.textContent += " Paper trades save to this account.";
            document.querySelector("#paper-storage-note").textContent = "Your paper portfolios are saved to your account.";
        }
        if (bridge) {
            bridge.hidden = false;
            const password = bridge.querySelector("#bridge-password");
            const result = bridge.querySelector("#bridge-status");
            const link = bridge.querySelector("#bridge-link");
            const login = bridge.querySelector("#bridge-login");
            const signup = bridge.querySelector("#bridge-signup");
            async function exchange(action) {
                link.disabled = login.disabled = signup.disabled = true;
                let status = 0;
                const body = new URLSearchParams({ csrf: bridge.dataset.csrf });
                if (action === "link") body.set("password", password.value);
                password.value = "";
                try {
                    const { data, error } = await client.auth.getSession();
                    if (error || !data.session || data.session.user.id !== user.id) throw new Error();
                    const response = await fetch("/account/identity/" + action, {
                        method: "POST", credentials: "same-origin",
                        headers: { Authorization: "Bearer " + data.session.access_token },
                        body, redirect: "error", cache: "no-store",
                    });
                    status = response.status;
                    if (status !== 204) throw new Error();
                    if (action === "link") result.textContent = "Identity linked. You can now open your research account.";
                    else location.assign("/account");
                } catch {
                    result.textContent = bridgeFailureMessage(action, status);
                } finally {
                    link.disabled = login.disabled = signup.disabled = false;
                }
            }
            link.addEventListener("click", () => exchange("link"));
            login.addEventListener("click", () => exchange("sign-in"));
            signup.addEventListener("click", () => exchange("sign-up"));
            if (bridge.dataset.active === "1") {
                // Re-check with Supabase every two minutes while this page is open and visible.
                const keeper = keepBridgeFresh({
                    client, userId: user.id, csrf: bridge.dataset.csrf,
                    onEnded: () => {
                        result.textContent = "Your research session ended. Choose Open linked research account to continue.";
                    },
                });
                document.addEventListener("visibilitychange", () => void keeper.tick());
            }
        }
        signOut.hidden = false;
        signOut.addEventListener("click", async () => {
            signOut.disabled = true;
            leaving = true;
            try {
                if (bridge && !(await endServerSession({ csrf: bridge.dataset.csrf }))) throw new Error();
                const { error } = await client.auth.signOut({ scope: "local" });
                if (error) throw error;
                location.reload();
            } catch {
                status.textContent = "Could not sign out. Try again.";
                signOut.disabled = false;
                leaving = false;
            }
        });
        return products ? cloudPortfolios(client, user.id, products) : null;
    }

    if (apple) {
        apple.hidden = false;
        apple.addEventListener("click", async () => {
            apple.disabled = true;
            try {
                const { error } = await client.auth.signInWithOAuth({
                    provider: "apple", options: { redirectTo: location.origin + "/paper" },
                });
                if (error) throw error;
            } catch {
                status.textContent = "Apple sign-in is unavailable. Try email sign-in.";
                apple.disabled = false;
            }
        });
    }
    form.hidden = false;
    if (callback) {
        panel.open = true;
        status.textContent = "This sign-in link could not be used. Request a new link in this browser.";
    }
    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const button = form.querySelector("button");
        button.disabled = true;
        status.textContent = "Requesting sign-in link…";
        try {
            const { error } = await client.auth.signInWithOtp({
                email: emailField.value.trim(),
                options: { emailRedirectTo: `${location.origin}/paper` }
            });
            if (error) throw error;
            status.textContent = "Check your email and open the sign-in link in this browser.";
        } catch {
            status.textContent = "Could not send a sign-in link. Check the address and try again in a minute.";
        } finally {
            button.disabled = false;
        }
    });
    return null;
}
