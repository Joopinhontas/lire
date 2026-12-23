// Injected by the reverse proxy at the top of Komga's <head> (/komga), loaded before anything else on the page.
// Lire signed this person in to Komga through the identity provider; Komga always lands on its home page
// (?server_redirect=Y). Go where Lire asked instead (a book, Kavita's own sign-in, or Lire) before Komga loads
// its own scripts. kavita-overlay.js does the same at the end of the page, for proxies without this line.
(() => {
  if (!location.pathname.startsWith("/komga") || !new URLSearchParams(location.search).has("server_redirect")) return;
  const cookie = document.cookie.split("; ").find((c) => c.startsWith("lire_next="));
  if (!cookie) return;
  document.cookie = "lire_next=; path=/; max-age=0";
  let next = "";
  try { next = decodeURIComponent(cookie.slice("lire_next=".length).replace(/^"|"$/g, "")); } catch { /* ignore */ }
  if (next.startsWith("/") && !next.startsWith("//") && !next.includes("\\")) location.replace(next);
})();
