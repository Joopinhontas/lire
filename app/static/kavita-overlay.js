// Injected by the reverse proxy into Kavita (/kavita) and Komga (/komga) pages served under Lire's domain:
// a "back to Lire" button, hidden while a book is open; on Komga, the end of Lire's silent sign-in.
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
  let last = "";
  const sync = () => {
    if (location.pathname === last) return;
    last = location.pathname;
    button.dataset.hidden = readerRoute.test(last) ? "true" : "false";
  };
  sync();
  setInterval(sync, 500);
})();
