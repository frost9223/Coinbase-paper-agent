// Playwright-only stand-in for the SDK boundary used by static/paper-account.js.
// The simulated link can be redeemed only in the tab that requested it.
window.supabase = {
    createClient(url, key, options) {
        if (url !== "https://paper.invalid" || key !== "sb_publishable_fixture" ||
            options.auth.flowType !== "pkce") throw new Error("Unexpected test client");

        const pending = sessionStorage.getItem("pendingEmail");
        if (pending && new URL(location.href).searchParams.get("code") === "fixture") {
            sessionStorage.removeItem("pendingEmail");
            localStorage.setItem("paperEmail", pending);
            history.replaceState(null, "", "/paper");
        }
        const email = localStorage.getItem("paperEmail");
        const user = email ? { id: "fixture-" + email.split("@")[0], email } : null;

        return {
            auth: {
                async getSession() {
                    return { data: { session: user ? { user } : null }, error: null };
                },
                onAuthStateChange() {}, // Each sign-in and sign-out navigates to a new page.
                async signInWithOtp({ email, options }) {
                    if (options.emailRedirectTo !== location.origin + "/paper") {
                        throw new Error("Wrong paper sign-in destination");
                    }
                    sessionStorage.setItem("pendingEmail", email);
                    return { error: null };
                },
                async signOut({ scope }) {
                    if (scope !== "local") throw new Error("Expected local sign-out");
                    localStorage.removeItem("paperEmail");
                    return { error: null };
                },
            },
            from(table) {
                if (!user || table !== "paper_portfolios") throw new Error("Unexpected portfolio access");
                const filters = {};
                let operation = "select";
                let values = null;
                async function execute() {
                    const data = await window.testPaperRow(user.id, operation, filters, values);
                    return { data, error: null };
                }
                return {
                    select() { return this; },
                    eq(field, value) { filters[field] = value; return this; },
                    insert(row) { operation = "insert"; values = row; return this; },
                    update(row) { operation = "update"; values = row; return this; },
                    single: execute,
                    maybeSingle: execute,
                };
            },
        };
    },
};
