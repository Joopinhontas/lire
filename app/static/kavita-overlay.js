// Injected by the reverse proxy into Kavita (/kavita) and Komga (/komga) pages served under Lire's domain:
// a "back to Lire" button; on Komga, the end of Lire's silent sign-in. While a book is open the button stays out of
// the way: there for a moment at the opening, then each time the reader's own bars are (a tap in the middle of the page).
(() => {
  // Lire signed this person in to Komga through the identity provider; Komga always lands on its home page
  // (?server_redirect=Y). Go where Lire asked instead: a book, or Kavita's own sign-in, or Lire. reader-next.js,
  // injected at the top of the page, usually did it already; this is for proxies that only add this script.
  if (location.pathname.startsWith("/komga") && new URLSearchParams(location.search).has("server_redirect")) {
    const cookie = document.cookie.split("; ").find((c) => c.startsWith("lire_next="));
    if (cookie) {
      document.cookie = "lire_next=; path=/; max-age=0";
      let next = "";
      try { next = decodeURIComponent(cookie.slice("lire_next=".length).replace(/^"|"$/g, "")); } catch { /* ignore */ }
      if (next.startsWith("/") && !next.startsWith("//") && !next.includes("\\")) {
        location.replace(next);
        return;
      }
    }
  }
  const button = document.getElementById("lire-back");
  if (!button) return;
  const readerRoute = location.pathname.startsWith("/komga") ? /\/book\/[^/]+\/read/ : /\/(manga|book|pdf|reader)\//;
  const MOMENT = 4000;
  // Bars that come and go with a tap: Komga's (books and comics), Kavita's (comics).
  const BARS = "header.settings.v-toolbar, .fixed-bottom.overlay";
  // Bars Kavita always shows around a text or a PDF: they only say how high the button goes.
  const FIXED_BARS = ".bottom-bar";
  let last = "", until = 0, height = -1;
  const boxes = (selector) => [...document.querySelectorAll(selector)].map((el) => el.getBoundingClientRect())
    .filter((box) => box.height > 0 && box.bottom > 0 && box.top < innerHeight);
  const sync = () => {
    const reading = readerRoute.test(location.pathname);
    if (location.pathname !== last) {
      last = location.pathname;
      until = Date.now() + MOMENT;
    }
    const bars = reading ? boxes(BARS) : [];
    const low = reading ? [...bars, ...boxes(FIXED_BARS)].filter((box) => box.bottom > innerHeight - 8) : [];
    const above = Math.round(low.reduce((most, box) => Math.max(most, innerHeight - box.top), 0));
    if (above !== height) {
      height = above;
      button.style.setProperty("--lire-bars", `${above}px`);
    }
    const hidden = String(reading && !bars.length && Date.now() > until);
    if (button.dataset.hidden !== hidden) button.dataset.hidden = hidden;
  };
  // Kavita's texts and PDFs, where the bars never leave (or only in immersive mode): a tap in the middle of the page
  // brings the button back for a moment.
  document.addEventListener("click", (event) => {
    if (!readerRoute.test(location.pathname) || event.target.closest?.("a, button, input, select")) return;
    if (Math.abs(event.clientX / innerWidth - 0.5) > 0.25) return;
    if (/\/(book|pdf)\/[^/]+$/.test(location.pathname)) until = Date.now() + MOMENT;
    setTimeout(sync, 60);
  }, true);
  sync();
  setInterval(sync, 300);
})();
