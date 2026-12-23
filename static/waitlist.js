// Keep the form in this tab on failure. The normal POST and 303 redirect
// remain the fallback. Never copy form values to a URL or browser storage.
(() => {
  const form = document.querySelector("#early-access .waitlist-form");
  if (!form || !window.fetch || !window.AbortController || !window.FormData) return;
  const submit = form.querySelector("button");
  const label = submit.textContent;

  function show(message, joined) {
    const note = document.createElement("p");
    note.className = joined ? "notice-ok" : "alert";
    note.setAttribute("role", joined ? "status" : "alert");
    note.tabIndex = -1;
    note.textContent = message;
    form.before(note);
    note.focus();
    note.scrollIntoView({ block: "center" });
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    const body = new FormData(form);
    const fields = Array.from(form.elements).filter(field => !field.disabled);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 20000);
    form.parentElement.querySelector(".notice-ok, .alert")?.remove();
    for (const field of fields) field.disabled = true;
    submit.textContent = "Joining…";
    try {
      const response = await fetch(form.action, {
        method: "POST", body, mode: "same-origin", signal: controller.signal,
      });
      const url = new URL(response.url);
      const result = url.searchParams.get("waitlist");
      if (!response.ok || !response.redirected || url.origin !== location.origin ||
          url.pathname !== location.pathname || !["joined", "invalid", "busy", "offline"].includes(result)) {
        throw new Error("Unexpected waitlist response");
      }
      // Read the existing server message as text. Never import response markup.
      const joined = result === "joined";
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const message = page.querySelector(joined ? "#early-access [role=status]" : "#early-access [role=alert]");
      if (!message?.textContent.trim()) throw new Error("Missing waitlist message");
      history.replaceState(null, "", location.pathname + "?waitlist=" + result + "#early-access");
      if (joined) form.reset();
      show(message.textContent, joined);
    } catch {
      show("We couldn’t confirm your signup. Your details are still here. Please try again later.", false);
      if (new URL(location.href).searchParams.has("waitlist")) {
        history.replaceState(null, "", location.pathname + "#early-access");
      }
    } finally {
      clearTimeout(timer);
      for (const field of fields) field.disabled = false;
      submit.textContent = label;
    }
  });
})();
