export function setupWakeLock() {
    const checkbox = document.querySelector("#auto-keep-awake");
    const status = document.querySelector("#wake-status");
    if (!checkbox || !status) return () => {};

    const manager = navigator.wakeLock;
    if (typeof manager?.request !== "function") {
        checkbox.disabled = true;
        status.textContent = "Screen wake lock is unavailable in this browser.";
        return () => {};
    }

    checkbox.disabled = false;
    let active = false;
    let suspended = false;
    let pending = false;
    let interrupted = false;
    let lock;
    const shouldHold = () => active && checkbox.checked && !document.hidden && !suspended;

    const update = async () => {
        if (!shouldHold()) {
            if (pending) interrupted = true;
            if (lock) {
                const previous = lock;
                lock = undefined;
                void previous.release().catch(() => {});
            }
            if (!checkbox.checked) status.textContent = "";
            else if (!active) status.textContent = "Start auto checks to keep the screen awake.";
            else status.textContent = "Screen wake lock pauses when this page is hidden.";
            return;
        }
        if (lock && !lock.released) return;
        status.textContent = "Requesting screen wake lock…";
        if (pending) return;

        pending = true;
        interrupted = false;
        try {
            const next = await manager.request("screen");
            if (!shouldHold()) {
                void next.release().catch(() => {});
                return;
            }
            if (next.released) {
                status.textContent = "The browser released the screen wake lock.";
                return;
            }
            lock = next;
            status.textContent = "Screen wake lock is on.";
            next.addEventListener("release", () => {
                if (lock !== next) return;
                lock = undefined;
                if (shouldHold()) status.textContent = "The browser released the screen wake lock.";
            });
        } catch {
            if (shouldHold()) status.textContent = "The browser could not keep the screen awake.";
        } finally {
            pending = false;
            if (interrupted && !lock && shouldHold()) void update();
        }
    };

    checkbox.addEventListener("change", update);
    document.addEventListener("visibilitychange", update);
    document.addEventListener("resume", update);
    window.addEventListener("pagehide", () => {
        suspended = true;
        void update();
    });
    window.addEventListener("pageshow", () => {
        suspended = false;
        void update();
    });
    void update();

    return (isActive) => {
        active = isActive;
        void update();
    };
}
