/* KepUI Core 1.0 - bağımlılıksız. Kullanım: <button data-kp="side-toggle"> */
(() => {
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const store = {
    get: (k) => { try { return localStorage.getItem("kp:" + k); } catch { return null; } },
    set: (k, v) => { try { localStorage.setItem("kp:" + k, v); } catch { /* depolama kapalı */ } },
  };

  const theme = {
    mode: store.get("mode") || "system",
    apply() {
      const dark = this.mode === "dark" || (this.mode === "system" && system.matches);
      root.dataset.bsTheme = dark ? "dark" : "light";
    },
    set(mode) { this.mode = mode; store.set("mode", mode); this.apply(); },
    toggle() { this.set(root.dataset.bsTheme === "dark" ? "light" : "dark"); },
    accent(name) { root.dataset.kpAccent = name; store.set("accent", name); },
    // Yazı yönü: dir="rtl" + Bootstrap'in RTL dosyası (sayfa kendi dir'ini koymuşsa o geçerli)
    dir(d) {
      root.dir = d;
      const bs = document.querySelector('link[href$="bootstrap.min.css"], link[href$="bootstrap.rtl.min.css"]');
      if (bs) bs.href = bs.getAttribute("href").replace(/bootstrap(\.rtl)?\.min\.css$/, d === "rtl" ? "bootstrap.rtl.min.css" : "bootstrap.min.css");
    },
    setDir(d) { store.set("dir", d); this.dir(d); },
    // Hareket: "system" işletim sisteminin "hareketi azalt" tercihine uyar, "on" animasyonları yine de oynatır
    motion(v) { if (v === "on") root.dataset.kpMotion = "on"; else delete root.dataset.kpMotion; store.set("motion", v); },
    reduced: () => root.dataset.kpMotion !== "on" && !root.hasAttribute("data-kp-motion-demo") && matchMedia("(prefers-reduced-motion: reduce)").matches,
  };
  theme.apply();
  root.dataset.kpAccent = store.get("accent") || "default";
  if (store.get("dir") && !root.hasAttribute("data-kp-dir-fixed")) theme.dir(store.get("dir"));
  if (store.get("motion") === "on") root.dataset.kpMotion = "on";
  system.addEventListener("change", () => theme.apply());

  const app = () => document.querySelector(".kp-app");
  const wide = () => matchMedia("(min-width: 992px)").matches;
  const layout = {
    toggleSide() { app().classList.toggle(wide() ? "is-side-closed" : "is-side-open"); },
    togglePanel() { app().classList.toggle("is-panel-open"); },
    closeOverlays() { app().classList.remove("is-side-open", "is-panel-open"); },
    search(open) {
      const bar = document.querySelector(".kp-bar");
      bar.classList.toggle("is-searching", open);
      if (open) bar.querySelector(".kp-search input").focus();
    },
    busy(on) { document.querySelector(".kp-bar").classList.toggle("is-busy", on); },
  };

  // Kart API'si: data-kp="card-*" kartın içinden ya da data-kp-target="#id" ile dışarıdan; JS'ten kp.card("#id", "reload")
  const cardOf = (el) => (el.dataset.kpTarget ? document.querySelector(el.dataset.kpTarget) : el.closest(".kp-card"));
  // Durumu tetikleyen butonlara yansıt (ekran okuyucular için)
  const sync = (c) => {
    const id = c.id ? `[data-kp-target="#${CSS.escape(c.id)}"]` : null;
    const buttons = [...c.querySelectorAll("[data-kp]"), ...(id ? document.querySelectorAll(id) : [])];
    buttons.forEach((b) => {
      if (b.dataset.kp === "card-collapse") b.setAttribute("aria-expanded", !c.classList.contains("is-collapsed"));
      if (b.dataset.kp === "card-full") b.setAttribute("aria-pressed", c.classList.contains("is-full"));
    });
  };
  const card = {
    collapse: (c, on) => { c.classList.toggle("is-collapsed", on); sync(c); },
    full: (c, on) => { c.classList.toggle("is-full", on); sync(c); },
    close: (c) => { c.classList.remove("is-full"); c.hidden = true; sync(c); c.dispatchEvent(new CustomEvent("kp:close", { bubbles: true })); },
    open: (c) => (c.hidden = false),
    loading: (c, on) => c.classList.toggle("is-loading", on),
    reload: (c) => {
      c.classList.add("is-loading");
      // Gerçek uygulamada preventDefault edip veri gelince kp.card(c, "loading", false) çağırın
      if (c.dispatchEvent(new CustomEvent("kp:reload", { bubbles: true, cancelable: true })))
        setTimeout(() => c.classList.remove("is-loading"), 1200);
    },
  };
  // Hedef bulunamazsa (yanlış data-kp-target) sessizce hiçbir şey yapma
  const onCard = (name) => (el) => { const c = cardOf(el); if (c) card[name](c); };
  const actions = {
    "side-toggle": () => layout.toggleSide(),
    "panel-toggle": () => layout.togglePanel(),
    "close-overlays": () => layout.closeOverlays(),
    "mode-toggle": () => theme.toggle(),
    "mode": (el) => theme.set(el.dataset.kpValue),
    "accent": (el) => theme.accent(el.dataset.kpValue),
    "dir": (el) => theme.setDir(el.dataset.kpValue),
    "motion": (el) => theme.motion(el.dataset.kpValue),
    "search-open": () => layout.search(true),
    "search-close": () => layout.search(false),
    "menu": (el) => el.setAttribute("aria-expanded", el.parentElement.classList.toggle("is-open")),
    "card-collapse": onCard("collapse"),
    "card-full": onCard("full"),
    "card-close": onCard("close"),
    "card-open": onCard("open"),
    "card-loading": onCard("loading"),
    "card-reload": onCard("reload"),
  };

  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-kp]");
    if (el) actions[el.dataset.kp]?.(el);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    layout.closeOverlays();
    layout.search(false);
    const full = document.querySelector(".kp-card.is-full");
    if (full) card.full(full, false);
  });
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-kp-year]").forEach((el) => (el.textContent = new Date().getFullYear()));
  });

  window.kp = { theme, layout,
    card: (target, action, on) => { const c = typeof target === "string" ? document.querySelector(target) : target; if (c && card[action]) card[action](c, on); return c; } };
})();
