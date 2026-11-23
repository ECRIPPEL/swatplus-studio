// Two guards set once, before the app renders.
//
// The session key: the desktop app opens its window at `/#token=<key>`, and
// the local server answers `/api/` requests only with that key, so other
// programs on the computer cannot use the API. The key is kept for this
// window (sessionStorage), taken off the address, and added to every
// request this page makes to its own `/api/`.
//
// Outside links: a link to another site, in an AI answer for example, opens
// in the computer's browser, never in the app's window (which would lose
// the app and give the outside page the window's bridge to Windows).

const TOKEN_KEY = "swatplus-ai-session";
const TOKEN_HEADER = "X-SWATplus-Token";
const WEB_SCHEMES = new Set(["http:", "https:", "mailto:"]);

function sessionToken(): string | null {
  const given = /(?:^#|&)token=([^&]+)/.exec(window.location.hash)?.[1];
  if (given) {
    const token = decodeURIComponent(given);
    try {
      window.sessionStorage.setItem(TOKEN_KEY, token);
    } catch {
      // Kept in memory only: a reload of the window would lose it.
    }
    window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    return token;
  }
  try {
    return window.sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function sendTokenWithApiRequests(token: string): void {
  const realFetch = window.fetch.bind(window);
  window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = input instanceof Request ? input.url : String(input);
    const url = new URL(raw, window.location.href);
    if (url.origin !== window.location.origin || !url.pathname.startsWith("/api/")) {
      return realFetch(input, init);
    }
    const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
    headers.set(TOKEN_HEADER, token);
    return realFetch(input, { ...init, headers });
  };
}

function openOutsideLinksInTheBrowser(): void {
  document.addEventListener(
    "click",
    (event) => {
      const target = event.target instanceof Element ? event.target.closest("a[href]") : null;
      if (!(target instanceof HTMLAnchorElement)) return;
      const url = new URL(target.href, window.location.href);
      if (url.origin === window.location.origin) return;
      event.preventDefault();
      if (WEB_SCHEMES.has(url.protocol)) window.open(url.href, "_blank", "noopener,noreferrer");
    },
    true
  );
}

export function installWindowGuards(): void {
  const token = sessionToken();
  if (token) sendTokenWithApiRequests(token);
  openOutsideLinksInTheBrowser();
}
