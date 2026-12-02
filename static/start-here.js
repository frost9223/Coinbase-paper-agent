// First-visit guide on /paper. It stays hidden once dismissed in this browser.
// Storage can be unavailable (private modes, blocked storage); the guide then shows each visit.
const KEY = "north-start-here-dismissed";
const card = document.getElementById("start-here");

function dismissed() {
  try {
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

if (card && !dismissed()) {
  card.hidden = false;
  card.querySelector("[data-start-dismiss]")?.addEventListener("click", () => {
    card.hidden = true;
    try {
      localStorage.setItem(KEY, "1");
    } catch {
      // Hidden for this visit only.
    }
  });
}
