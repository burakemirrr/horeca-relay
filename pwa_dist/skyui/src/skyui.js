/* SkyUI Core 1.0 - zero dependencies. Usage: <button data-sky="side-toggle"> */
(() => {
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const store = {
    get: (k) => { try { return localStorage.getItem("sky:" + k); } catch { return null; } },
    set: (k, v) => { try { localStorage.setItem("sky:" + k, v); } catch { /* storage disabled */ } },
  };

  const theme = {
    mode: store.get("mode") || "dark",
    apply() {
      const dark = this.mode === "dark" || (this.mode === "system" && system.matches);
      root.dataset.bsTheme = dark ? "dark" : "light";
    },
    set(mode) { this.mode = mode; store.set("mode", mode); this.apply(); },
    toggle() { this.set(root.dataset.bsTheme === "dark" ? "light" : "dark"); },
    accent(name) { root.dataset.skyAccent = name; store.set("accent", name); },
    dir(d) {
      root.dir = d;
      const bs = document.querySelector('link[href$="bootstrap.min.css"], link[href$="bootstrap.rtl.min.css"]');
      if (bs) bs.href = bs.getAttribute("href").replace(/bootstrap(\.rtl)?\.min\.css$/, d === "rtl" ? "bootstrap.rtl.min.css" : "bootstrap.min.css");
    },
    setDir(d) { store.set("dir", d); this.dir(d); },
    motion(v) { if (v === "on") root.dataset.skyMotion = "on"; else delete root.dataset.skyMotion; store.set("motion", v); },
    reduced: () => root.dataset.skyMotion !== "on" && !root.hasAttribute("data-sky-motion-demo") && matchMedia("(prefers-reduced-motion: reduce)").matches,
  };
  theme.apply();
  root.dataset.skyAccent = store.get("accent") || "default";
  if (store.get("dir") && !root.hasAttribute("data-sky-dir-fixed")) theme.dir(store.get("dir"));
  if (store.get("motion") === "on") root.dataset.skyMotion = "on";
  system.addEventListener("change", () => theme.apply());

  const app = () => document.querySelector(".sky-app");
  const wide = () => matchMedia("(min-width: 992px)").matches;
  const layout = {
    toggleSide() { app()?.classList.toggle(wide() ? "is-side-closed" : "is-side-open"); },
    togglePanel() { app()?.classList.toggle("is-panel-open"); },
    closeOverlays() { app()?.classList.remove("is-side-open", "is-panel-open"); },
    search(open) {
      const bar = document.querySelector(".sky-bar");
      if (!bar) return;
      bar.classList.toggle("is-searching", open);
      if (open) bar.querySelector(".sky-search input")?.focus();
    },
    busy(on) { document.querySelector(".sky-bar")?.classList.toggle("is-busy", on); },
    fullscreen() {
      if (!document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {});
      else document.exitFullscreen?.().catch(() => {});
    },
  };

  // Card API: data-sky="card-*" inside card or via data-sky-target="#id"; JS: sky.card("#id", "reload")
  const cardOf = (el) => (el.dataset.skyTarget ? document.querySelector(el.dataset.skyTarget) : el.closest(".sky-card"));
  const sync = (c) => {
    const id = c.id ? `[data-sky-target="#${CSS.escape(c.id)}"]` : null;
    const buttons = [...c.querySelectorAll("[data-sky]"), ...(id ? document.querySelectorAll(id) : [])];
    buttons.forEach((b) => {
      if (b.dataset.sky === "card-collapse") b.setAttribute("aria-expanded", !c.classList.contains("is-collapsed"));
      if (b.dataset.sky === "card-full") b.setAttribute("aria-pressed", c.classList.contains("is-full"));
    });
  };
  const card = {
    collapse: (c, on) => { c.classList.toggle("is-collapsed", on); sync(c); },
    full: (c, on) => { c.classList.toggle("is-full", on); sync(c); },
    close: (c) => { c.classList.remove("is-full"); c.hidden = true; sync(c); c.dispatchEvent(new CustomEvent("sky:close", { bubbles: true })); },
    open: (c) => (c.hidden = false),
    loading: (c, on) => c.classList.toggle("is-loading", on),
    reload: (c) => {
      c.classList.add("is-loading");
      if (c.dispatchEvent(new CustomEvent("sky:reload", { bubbles: true, cancelable: true })))
        setTimeout(() => c.classList.remove("is-loading"), 1200);
    },
  };

  // Command Palette (Ctrl+K) delegates to React CommandPalette in SPA mode
  function openCmd() {
    window.dispatchEvent(new CustomEvent("sw:open-cmd"));
  }

  const onCard = (name) => (el) => { const c = cardOf(el); if (c) card[name](c); };
  const actions = {
    "side-toggle": () => layout.toggleSide(),
    "panel-toggle": () => layout.togglePanel(),
    "close-overlays": () => layout.closeOverlays(),
    "mode-toggle": () => theme.toggle(),
    "mode": (el) => theme.set(el.dataset.skyValue),
    "accent": (el) => theme.accent(el.dataset.skyValue),
    "dir": (el) => theme.setDir(el.dataset.skyValue),
    "motion": (el) => theme.motion(el.dataset.skyValue),
    "search-open": () => layout.search(true),
    "search-close": () => layout.search(false),
    "cmd-open": () => openCmd(),
    "fullscreen": () => layout.fullscreen(),
    "menu": (el) => el.setAttribute("aria-expanded", el.parentElement.classList.toggle("is-open")),
    "card-collapse": onCard("collapse"),
    "card-full": onCard("full"),
    "card-close": onCard("close"),
    "card-open": onCard("open"),
    "card-loading": onCard("loading"),
    "card-reload": onCard("reload"),
  };

  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-sky]");
    if (el) actions[el.dataset.sky]?.(el);
  });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openCmd();
      return;
    }
    if (e.key !== "Escape") return;
    layout.closeOverlays();
    layout.search(false);
    const full = document.querySelector(".sky-card.is-full");
    if (full) card.full(full, false);
  });
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-sky-year]").forEach((el) => (el.textContent = new Date().getFullYear()));
    // Sidebar "Jump to a page" live filter
    const jump = document.querySelector("[data-sky-jump]");
    if (jump) {
      const menu = document.querySelector(".sky-sidebar .sky-menu");
      const groups = [...menu.querySelectorAll(":scope > li")];
      jump.addEventListener("input", () => {
        const q = jump.value.trim().toLowerCase();
        groups.forEach((li) => {
          if (li.classList.contains("sky-menu-title")) { li.hidden = !!q; return; }
          const sub = li.querySelector("ul");
          if (!sub) {
            li.hidden = !!q && !li.textContent.toLowerCase().includes(q);
            return;
          }
          const links = [...sub.querySelectorAll("li")];
          let hits = 0;
          links.forEach((subLi) => {
            const ok = !q || subLi.textContent.toLowerCase().includes(q);
            subLi.hidden = !ok;
            if (ok) hits++;
          });
          li.hidden = !!q && hits === 0;
          if (q && hits > 0) li.classList.add("is-open");
        });
      });
    }
  });

  window.sky = {
    theme,
    layout,
    cmd: openCmd,
    card: (target, action, on) => {
      const c = typeof target === "string" ? document.querySelector(target) : target;
      if (c && card[action]) card[action](c, on);
      return c;
    },
  };
})();
