/* SkyUI Core 1.0 - tablo, grafik, doğrulama ve Bootstrap bileşen bağlayıcıları */
document.addEventListener("DOMContentLoaded", () => {
  if (window.bootstrap) {
    document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((el) => new bootstrap.Tooltip(el));
    document.querySelectorAll('[data-bs-toggle="popover"]').forEach((el) => new bootstrap.Popover(el));
    document.querySelectorAll("[data-sky-toast]").forEach((el) =>
      el.addEventListener("click", () => bootstrap.Toast.getOrCreateInstance(el.dataset.skyToast).show()));
  }

  // Tablo: <input data-sky-filter="#id">, <th data-sky-sort>
  document.querySelectorAll("[data-sky-filter]").forEach((input) => {
    const rows = document.querySelectorAll(input.dataset.skyFilter + " tbody tr");
    input.addEventListener("input", () => {
      const q = input.value.toLocaleLowerCase("tr");
      rows.forEach((r) => (r.hidden = !r.textContent.toLocaleLowerCase("tr").includes(q)));
    });
  });
  const collator = new Intl.Collator("tr", { numeric: true });
  // Sıralama anahtarı: hücrede data-sky-sort-value varsa o (ör. "2026-12-04" görünen "Dec 4" için), yoksa metin
  const key = (td) => td.dataset.skySortValue ?? td.textContent.trim();
  document.querySelectorAll("th[data-sky-sort]").forEach((th) => {
    th.tabIndex = 0;
    const sort = () => {
      const dir = th.getAttribute("aria-sort") === "ascending" ? -1 : 1;
      const body = th.closest("table").tBodies[0];
      th.parentElement.querySelectorAll("th").forEach((o) => o.removeAttribute("aria-sort"));
      th.setAttribute("aria-sort", dir === 1 ? "ascending" : "descending");
      [...body.rows]
        .sort((a, b) => dir * collator.compare(key(a.cells[th.cellIndex]), key(b.cells[th.cellIndex])))
        .forEach((r) => body.append(r));
    };
    th.addEventListener("click", sort);
    th.addEventListener("keydown", (e) => e.key === "Enter" && sort());
  });

  document.querySelectorAll("form[data-sky-validate]").forEach((form) =>
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      form.classList.add("was-validated");
    }));

  // Grafik: <canvas data-sky-chart="line" data-values="1,2,3">
  if (!window.Chart) return;
  const charts = [];
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  // Herhangi bir CSS rengine saydamlık ekler (#hex, rgb(), hsl() …): tuvale verip normalleşmiş halini okur
  const probe = document.createElement("canvas").getContext("2d");
  const alpha = (c, a) => {
    probe.fillStyle = "#000"; probe.fillStyle = c;
    const v = probe.fillStyle;
    if (v.startsWith("#")) return `rgba(${parseInt(v.slice(1, 3), 16)}, ${parseInt(v.slice(3, 5), 16)}, ${parseInt(v.slice(5, 7), 16)}, ${a})`;
    return v.replace(/rgba?\(([^)]+?)(?:,\s*[\d.]+)?\)/, `rgba($1, ${a})`);
  };
  const palette = () => ["--sky-accent", "--sky-series-2", "--sky-series-3", "--sky-series-4", "--sky-series-5", "--sky-series-6"].map(css);
  const resolveColor = (token, fallback) => (token && token.startsWith("--") ? css(token) : token) || fallback;
  const paint = (chart) => {
    const type = chart.config.type, colors = palette(), round = ["pie", "doughnut", "polarArea"].includes(type);
    const customColors = chart.$skyColors ? chart.$skyColors.map((t, i) => resolveColor(t, colors[i % colors.length])) : null;
    if (chart.$skySeries) {
      chart.data.datasets.forEach((ds, i) => {
        const c = resolveColor(ds.$skyColor, colors[i % colors.length]), kind = ds.type || type;
        ds.borderColor = c;
        ds.backgroundColor = kind === "bar" ? (chart.$skySeries === "soft" ? alpha(c, 0.6) : c) : ds.fill ? alpha(c, 0.14) : c;
        ds.pointBackgroundColor = c;
      });
    } else {
      const heroBox = chart.canvas.closest(".sky-bento-hero, .sky-hero-mrr, .sky-hero-strip");
      const themedBox = chart.canvas.closest(".sky-card.is-themed");
      const surfaceInk = heroBox ? "rgba(255, 255, 255, 0.92)" : themedBox ? getComputedStyle(themedBox).color : null;
      const c0 = surfaceInk || (customColors ? customColors[0] : colors[0]);
      Object.assign(chart.data.datasets[0], {
        backgroundColor: round ? (customColors || colors) : type === "bar" ? (surfaceInk ? alpha(c0, 0.72) : resolveColor(chart.$skyBarColor, css("--sky-chart-a"))) : alpha(c0, surfaceInk ? 0.18 : 0.18),
        borderColor: round ? css("--sky-surface") : type === "bar" ? (surfaceInk ? alpha(c0, 0.9) : resolveColor(chart.$skyBarColor, css("--sky-chart-a"))) : c0,
      });
      if (chart.data.datasets[1]) chart.data.datasets[1].backgroundColor = css("--sky-chart-b");
    }
    if (chart.$skySpark) return chart.update();
    for (const [k, scale] of Object.entries(chart.options.scales || {})) {
      scale.grid = k === "y1" ? { drawOnChartArea: false } : { color: css("--sky-line") };
      scale.ticks = { padding: 4, ...scale.ticks, color: css("--sky-muted"), backdropColor: "transparent" };
    }
    chart.options.plugins.legend.labels = { color: css("--sky-muted"), boxWidth: 10, boxHeight: 10, usePointStyle: true };
    chart.options.plugins.tooltip = {
      ...chart.options.plugins.tooltip,
      backgroundColor: css("--sky-surface"),
      titleColor: css("--sky-text"),
      bodyColor: css("--sky-text"),
      borderColor: css("--sky-line-strong") || css("--sky-line"),
      borderWidth: 1,
      padding: 10,
      cornerRadius: 8,
    };
    chart.update();
  };
  Chart.defaults.font.family = '"Inter", "Segoe UI Variable", system-ui, sans-serif';
  if (window.sky?.theme.reduced()) Chart.defaults.animation = false;
  document.querySelectorAll("[data-sky-chart]").forEach((canvas) => {
    const kind = canvas.dataset.skyChart;
    const spark = kind === "sparkline" || kind === "sparkbar";
    const type = { sparkline: "line", sparkbar: "bar", area: "line", hbar: "bar", polar: "polarArea" }[kind] || kind;
    const horizontal = kind === "hbar" || "horizontal" in canvas.dataset;
    const values = (canvas.dataset.values || "").split(",").map(Number);
    const series = canvas.dataset.series ? JSON.parse(canvas.dataset.series) : null;
    const labels = canvas.dataset.labels ? canvas.dataset.labels.split("|") : "Mon,Tue,Wed,Thu,Fri,Sat,Sun".split(",").slice(0, series ? series[0].values.length : values.length);
    const d = canvas.dataset;
    const wrap = canvas.closest(".sky-chart");
    if (wrap && wrap.parentElement?.classList.contains("sky-card-body") && !wrap.nextElementSibling && wrap.style.height) {
      wrap.style.minHeight = wrap.style.height;
      wrap.style.height = "auto";
    }
    const baseScales = { line: { x: {}, y: {} }, bar: { x: {}, y: {} }, radar: { r: {} }, polarArea: { r: {} } }[type] || {};
    const scales = spark ? { x: { display: false, offset: false }, y: { display: false } } : baseScales;
    if ("stacked" in d) {
      if (scales.x) scales.x.stacked = true;
      if (scales.y) scales.y.stacked = true;
    }
    if (series?.some((x) => x.axis === "right") && !spark) {
      scales.y1 = { position: "right", grid: { drawOnChartArea: false }, ticks: {} };
    }
    if (!spark && scales.x && labels.some((l) => l === "")) {
      scales.x.ticks = { ...(scales.x.ticks || {}), autoSkip: false, maxRotation: 0 };
    }
    const rtl = document.documentElement.dir === "rtl";
    if (rtl && !spark && scales[horizontal ? "y" : "x"]) scales[horizontal ? "y" : "x"].reverse = !horizontal;
    if (rtl && !spark && scales[horizontal ? "x" : "y"]) scales[horizontal ? "x" : "y"].position = horizontal ? undefined : "right";
    const valueAxis = scales[horizontal ? "x" : "y"] || scales.r;
    if (d.max && valueAxis) valueAxis.max = +d.max;
    if (d.suffix && valueAxis) valueAxis.ticks = { ...(valueAxis.ticks || {}), callback: (v) => v + d.suffix };
    const fill = kind === "area" || d.fill !== "off";
    const tension = d.tension !== undefined ? +d.tension : 0.35;
    const borderWidth = d.stroke ? +d.stroke : 2;
    const datasets = series
      ? series.map((x) => ({
          label: x.label,
          data: x.values,
          type: x.type,
          yAxisID: x.axis === "right" ? "y1" : undefined,
          stack: "stacked" in d && x.type !== "line" ? "s" : undefined,
          fill: x.fill ?? (type === "line" && fill && series.length < 3),
          tension: x.tension ?? tension,
          borderRadius: 6,
          categoryPercentage: 0.84,
          barPercentage: 0.9,
          pointRadius: x.dashed ? 0 : 3,
          borderWidth: x.stroke ?? borderWidth,
          borderDash: x.dashed ? [5, 5] : undefined,
          order: x.type === "line" ? 0 : 1,
          $skyColor: x.color,
        }))
      : [{ label: d.label || "This week", data: values, fill, tension, borderRadius: 6, categoryPercentage: 0.84, barPercentage: 0.9, pointRadius: spark ? 0 : 3, borderWidth }];
    const isRound = ["pie", "doughnut", "polarArea"].includes(type);
    const chart = new Chart(canvas, {
      type,
      data: { labels: spark ? values.map(() => "") : labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: horizontal ? "y" : "x",
        cutout: d.cutout,
        scales,
        plugins: {
          legend: { rtl, display: !spark && d.legend !== "off", position: d.legend === "bottom" ? "bottom" : "top" },
          tooltip: { rtl, enabled: !spark },
        },
        layout: spark ? { padding: { top: 2, bottom: 0, left: 0, right: 0 } } : isRound ? { padding: 0 } : { padding: { top: 4, right: 4, bottom: 0, left: 0 } },
      },
    });
    if (series) chart.$skySeries = d.tone || true;
    if (spark) chart.$skySpark = true;
    if (d.colors) chart.$skyColors = d.colors.split(",").map((s) => s.trim());
    if (canvas.dataset.previous)
      chart.data.datasets.push({ label: "Last week", data: canvas.dataset.previous.split(",").map(Number), borderRadius: 6 });
    paint(chart);
    charts.push(chart);
  });
  new MutationObserver(() => charts.forEach(paint))
    .observe(document.documentElement, { attributeFilter: ["data-bs-theme", "data-sky-accent"] });
});

/* Eklenti bağlayıcıları: ilgili kütüphane sayfada yoksa atlanır */
document.addEventListener("DOMContentLoaded", () => {
  const $$ = (s) => document.querySelectorAll(s);

  // Takvim: <div data-sky-calendar="dayGridMonth|timeGridWeek|timeGridDay|listWeek" data-toolbar="off" data-events='[...]'>
  const day = (n, h) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10) + (h ? `T${h}` : ""); };
  const sampleEvents = () => [
    { title: "Kickoff", start: day(0, "09:00"), end: day(0, "10:00") }, { title: "Design review", start: day(2, "14:00"), end: day(2, "15:30"), color: "#2e7d40" },
    { title: "Release v2.4", start: day(6), end: day(8), color: "#9a5b12" }, { title: "1:1 with Mert", start: day(1, "11:00"), end: day(1, "11:30") },
    { title: "Board meeting", start: day(-2, "16:00"), end: day(-2, "17:30"), color: "#b8342c" }, { title: "Team offsite", start: day(12), end: day(15), color: "#6f46a0" },
  ];
  if (window.FullCalendar) $$("[data-sky-calendar]").forEach((cal) => {
    const d = cal.dataset, view = d.kpCalendar || "dayGridMonth";
    new FullCalendar.Calendar(cal, {
      initialView: view, editable: true, selectable: true, height: "auto", nowIndicator: true, firstDay: 1, slotMinTime: "07:00:00", slotMaxTime: "21:00:00",
      headerToolbar: d.toolbar === "off" ? false : { left: "prev,next today", center: "title", right: "dayGridMonth,timeGridWeek,listWeek" },
      events: d.events ? JSON.parse(d.events) : sampleEvents(),
      select: (info) => {
        const title = prompt("Event title");
        if (title) info.view.calendar.addEvent({ title, start: info.start, end: info.end, allDay: info.allDay });
      },
      // Araç çubuğu ikonları süs: düğmenin adı title'dan gelir
      viewDidMount: () => cal.querySelectorAll(".fc-icon[role=img]").forEach((i) => i.setAttribute("aria-hidden", "true")),
    }).render();
  });
  // Zengin metin: <div data-sky-quill="full|minimal|readonly">
  const quillBars = { minimal: [["bold", "italic", "underline"], ["link"], [{ list: "bullet" }]],
    full: [[{ header: [1, 2, 3, false] }], ["bold", "italic", "underline", "strike"], [{ color: [] }, { background: [] }], [{ list: "ordered" }, { list: "bullet" }], [{ align: [] }], ["blockquote", "code-block", "link"], ["clean"]] };
  if (window.Quill) $$("[data-sky-quill]").forEach((el) => {
    const kind = el.dataset.skyQuill || "snow";
    // readonly: araç çubuğu yok, düzenlenemez (yayınlanmış içeriği aynı stille göstermek için)
    const q = new Quill(el, { theme: "snow", readOnly: kind === "readonly", placeholder: el.dataset.placeholder || "", modules: { toolbar: kind === "readonly" ? false : quillBars[kind] || quillBars.full } });
    // Quill'in açılır seçicilerine ve araç düğmelerine erişilebilir ad
    const names = { header: "Heading", color: "Text color", background: "Highlight", align: "Alignment", size: "Size", font: "Font" };
    q.getModule("toolbar")?.container.querySelectorAll(".ql-picker").forEach((p) => {
      const k = [...p.classList].find((c) => c.startsWith("ql-") && c !== "ql-picker" && c !== "ql-color-picker" && c !== "ql-icon-picker")?.slice(3);
      p.querySelector(".ql-picker-label")?.setAttribute("aria-label", names[k] || k || "Options");
    });
  });
  // Markdown: <textarea data-sky-mde="full|minimal">
  if (window.EasyMDE) $$("textarea[data-sky-mde]").forEach((el) => new EasyMDE({
    element: el, spellChecker: false, minHeight: el.dataset.skyMde === "minimal" ? "7rem" : "300px", autoDownloadFontAwesome: false, status: el.dataset.skyMde === "minimal" ? false : ["lines", "words"],
    toolbar: el.dataset.skyMde === "minimal" ? ["bold", "italic", "link", "|", "preview"] : undefined,
  }).codemirror.getInputField().setAttribute("aria-label", el.labels?.[0]?.textContent.trim() || el.getAttribute("aria-label") || "Markdown"));
  // Tarih/saat: data-sky-date = single | range | multiple | time | datetime | inline | month
  const dateOpts = {
    time: { enableTime: true, noCalendar: true, time_24hr: true, dateFormat: "H:i" },
    datetime: { enableTime: true, time_24hr: true, dateFormat: "Y-m-d H:i" },
    inline: { inline: true }, range: { mode: "range" }, multiple: { mode: "multiple", conjunction: ", " },
  };
  if (window.flatpickr)
    $$("[data-sky-date]").forEach((el) => flatpickr(el, { allowInput: true, locale: { firstDayOfWeek: 1 }, weekNumbers: "weeks" in el.dataset, minDate: el.dataset.min || null,
      disable: "weekdaysOnly" in el.dataset ? [(d) => d.getDay() === 0 || d.getDay() === 6] : [], ...(dateOpts[el.dataset.skyDate] || {}) }));

  $$("[data-sky-count]").forEach((el) => {
    const out = el.parentElement.appendChild(document.createElement("div"));
    out.className = "form-text";
    const draw = () => (out.textContent = `${el.value.length} / ${el.maxLength}`);
    el.addEventListener("input", draw);
    draw();
  });
  $$("[data-sky-strength]").forEach((el) => {
    const bar = el.parentElement.appendChild(document.createElement("progress"));
    bar.className = "w-100";
    bar.setAttribute("aria-label", "Password strength");
    bar.max = 4;
    bar.value = 0;
    el.addEventListener("input", () =>
      (bar.value = [/.{8,}/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(el.value)).length));
  });

  // Diyaloglar: data-sky-dialog = success | error | warning | info | question | confirm | input | timer | image | html | chain | loading
  const dialogs = {
    confirm: () => Swal.fire({ title: "Delete this project?", text: "All 24 files will be removed. This cannot be undone.", icon: "warning", showCancelButton: true, confirmButtonText: "Delete", confirmButtonColor: getComputedStyle(document.documentElement).getPropertyValue("--bs-danger").trim() || "#dc3545", reverseButtons: true })
      .then((r) => r.isConfirmed && Swal.fire({ titleText: "Deleted", icon: "success", timer: 1400, showConfirmButton: false })),
    input: () => Swal.fire({ titleText: "Invite a teammate", input: "email", inputLabel: "Email address", inputPlaceholder: "name@company.com", showCancelButton: true, confirmButtonText: "Send invite" })
      .then((r) => r.value && Swal.fire({ toast: true, position: "top-end", timer: 2500, showConfirmButton: false, icon: "success", titleText: "Invite sent to " + r.value })),
    timer: () => Swal.fire({ titleText: "Saving changes…", timer: 2000, timerProgressBar: true, didOpen: () => Swal.showLoading() }),
    image: () => Swal.fire({ titleText: "New office", text: "Our Berlin studio opens in March.", imageUrl: "media/web/card-interior.jpg", imageHeight: 180, imageAlt: "Office interior" }),
    html: () => Swal.fire({ titleText: "Keyboard shortcuts", html: "<div style='text-align:left'><p><kbd>/</kbd> Search</p><p><kbd>G</kbd> then <kbd>D</kbd> Dashboard</p><p><kbd>Esc</kbd> Close panels</p></div>", confirmButtonText: "Got it" }),
    chain: async () => {
      const { value: plan } = await Swal.fire({ titleText: "Step 1 of 2 · Plan", input: "select", inputOptions: { pro: "Pro — $29", team: "Team — $79" }, confirmButtonText: "Next", showCancelButton: true });
      if (plan) Swal.fire({ titleText: "Step 2 of 2 · Confirm", text: `Switch to the ${plan === "pro" ? "Pro" : "Team"} plan?`, icon: "question", showCancelButton: true, confirmButtonText: "Confirm" });
    },
    loading: () => { Swal.fire({ titleText: "Connecting to Stripe…", allowOutsideClick: false, didOpen: () => Swal.showLoading() }); setTimeout(() => Swal.fire({ titleText: "Connected", icon: "success" }), 1600); },
  };
  $$("[data-sky-dialog]").forEach((el) => el.addEventListener("click", () => {
    const kind = el.dataset.skyDialog;
    (dialogs[kind] || (() => Swal.fire({ titleText: el.dataset.title || el.textContent.trim(), text: el.dataset.text || "This is an example dialog.", icon: kind })))();
  }));
  // Bildirim: data-sky-notify = success|error|warning|info ; data-pos = top-end|bottom-end|top|bottom-start…
  $$("[data-sky-notify]").forEach((el) => el.addEventListener("click", () => {
    const type = el.dataset.skyNotify;
    Swal.fire({ toast: true, position: el.dataset.pos || "top-end", timer: 2800, timerProgressBar: true, showConfirmButton: false, icon: type === "danger" ? "error" : type, titleText: el.dataset.text || el.textContent.trim() + " notification" });
  }));
  // (Bootstrap toast'ları yukarıdaki DOMContentLoaded bloğunda bağlanır)

  $$("[data-sky-zoom]").forEach((el) => el.addEventListener("click", () => {
    const box = document.getElementById("zoom");
    box.querySelector("img").src = el.dataset.skyZoom;
    bootstrap.Modal.getOrCreateInstance(box).show();
  }));
  $$("[data-sky-chat]").forEach((form) => form.addEventListener("submit", (e) => {
    e.preventDefault();
    const input = form.querySelector("input");
    if (!input.value.trim()) return;
    const bubble = document.createElement("div");
    bubble.className = "sky-bubble me";
    bubble.textContent = input.value;
    form.previousElementSibling.append(bubble);
    input.value = "";
  }));
});

/* Kalan bileşenler */
document.addEventListener("DOMContentLoaded", () => {
  const $$ = (s) => document.querySelectorAll(s);
  const on = (s, type, fn) => $$(s).forEach((el) => el.addEventListener(type, () => fn(el)));

  on("[data-sky-find]", "input", (el) => {
    const q = el.value.toLocaleLowerCase("tr");
    $$(el.dataset.skyFind).forEach((item) => (item.hidden = !item.textContent.toLocaleLowerCase("tr").includes(q)));
  });
  on("[data-sky-busy]", "click", (el) => window.sky.layout.busy(el.dataset.skyBusy === "on"));
  on("[data-sky-animate]", "click", (el) => {
    const actor = document.getElementById("actor");
    actor.className = "sky-actor";
    void actor.offsetWidth; // aynı animasyon yeniden başlasın
    actor.classList.add("a-" + el.dataset.skyAnimate);
  });
  // Sihirbaz: <div data-sky-wizard> içinde <ol class="sky-wizard"><li>…</li></ol>, her adım için <div data-sky-wizard-step>,
  // isteğe bağlı bitiş paneli <div data-sky-wizard-done hidden>, düğmeler data-sky-wizard-go="prev|next|skip".
  // Özet: <span data-sky-wizard-show="#alan-id"> her geçişte o alanın değerini (select'te seçenek metni, radio'da etiketi) yazar.
  // "next" o adımdaki zorunlu alanları doğrular; son adımda data-sky-finish yazısını gösterir. Her geçişte "sky:step" olayı.
  $$("[data-sky-wizard]").forEach((box) => {
    const steps = [...box.querySelectorAll("[data-sky-wizard-step]")];
    const marks = [...box.querySelectorAll(".sky-wizard > li")];
    const done = box.querySelector("[data-sky-wizard-done]");
    const btn = (k) => box.querySelectorAll(`[data-sky-wizard-go="${k}"]`);
    const next = btn("next");
    const labels = new Map([...next].map((b) => [b, b.innerHTML]));
    let at = Math.min(+box.dataset.skyWizard || 0, steps.length - 1);
    const show = (i, focus) => {
      at = i;
      const end = i >= steps.length;
      steps.forEach((s, k) => (s.hidden = k !== i));
      marks.forEach((m, k) => {
        m.classList.toggle("done", k < i);
        m.classList.toggle("active", k === i);
        k === i ? m.setAttribute("aria-current", "step") : m.removeAttribute("aria-current");
      });
      box.querySelectorAll("[data-sky-wizard-show]").forEach((out) => {
        const f = box.querySelector(out.dataset.skyWizardShow);
        const v = !f ? "" : f.tagName === "SELECT" ? [...f.selectedOptions].map((o) => o.text).join(", ")
          : f.type === "checkbox" || f.type === "radio" ? (f.checked ? f.labels?.[0]?.textContent.trim() || f.value : "") : f.value.trim();
        out.textContent = v || "—";
      });
      if (done) done.hidden = !end;
      box.querySelectorAll("[data-sky-wizard-nav]").forEach((n) => (n.hidden = end));
      btn("prev").forEach((b) => (b.disabled = i === 0));
      next.forEach((b) => (b.innerHTML = i === steps.length - 1 && b.dataset.skyFinish ? b.dataset.skyFinish : labels.get(b)));
      if (focus) (end ? done : steps[i])?.querySelector("input, select, textarea, button, h2, h3")?.focus({ preventScroll: true });
      box.dispatchEvent(new CustomEvent("sky:step", { bubbles: true, detail: { step: i, done: end } }));
    };
    const valid = () => {
      const fields = [...steps[at].querySelectorAll("input, select, textarea")];
      const bad = fields.find((f) => !f.checkValidity());
      steps[at].classList.toggle("was-validated", !!bad);
      bad?.focus();
      return !bad;
    };
    next.forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); if (valid()) show(at + 1, true); }));
    btn("skip").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); show(Math.min(at + 1, steps.length), true); }));
    btn("prev").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); if (at > 0) show(at - 1, true); }));
    btn("restart").forEach((b) => b.addEventListener("click", (e) => { e.preventDefault(); show(0, true); }));
    show(at);
  });

  // Ürün turu: <div class="sky-tour" data-sky-tour> içinde hedefler data-sky-tour-step="Başlık|Açıklama" (DOM sırasıyla),
  // bir .sky-tour-tip (data-sky-tour-count, -title, -text alanları, .sky-steps-dots) ve data-sky-tour-go="prev|next|end|start" düğmeleri.
  $$("[data-sky-tour]").forEach((box) => {
    const targets = [...box.querySelectorAll("[data-sky-tour-step]")];
    const tip = box.querySelector(".sky-tour-tip");
    if (!tip || !targets.length) return;
    const part = (a) => tip.querySelector(`[${a}]`);
    const dots = tip.querySelector(".sky-steps-dots");
    if (dots) dots.innerHTML = targets.map(() => "<span></span>").join("");
    const go = (k) => box.querySelectorAll(`[data-sky-tour-go="${k}"]`);
    const nextLabel = go("next")[0]?.innerHTML;
    let at = 0;
    tip.setAttribute("role", "dialog");
    const place = () => {
      const t = targets[at], rtl = getComputedStyle(box).direction === "rtl";
      const cw = box.clientWidth, tw = tip.offsetWidth;
      const x = Math.max(8, Math.min(t.offsetLeft, cw - tw - 8));
      tip.style.top = t.offsetTop + t.offsetHeight + 14 + "px";
      tip.style.insetInlineStart = (rtl ? cw - x - tw : x) + "px";
      const arrow = t.offsetLeft + t.offsetWidth / 2 - x;
      tip.style.setProperty("--sky-tour-arrow", Math.max(12, Math.min(tw - 24, rtl ? tw - arrow : arrow)) - 6 + "px");
    };
    const show = (i, focus) => {
      at = i;
      targets.forEach((t, k) => t.classList.toggle("sky-tour-spot", k === i));
      const [title, text = ""] = targets[i].dataset.skyTourStep.split("|");
      if (part("data-sky-tour-count")) part("data-sky-tour-count").textContent = `Step ${i + 1} of ${targets.length}`;
      if (part("data-sky-tour-title")) part("data-sky-tour-title").textContent = title;
      if (part("data-sky-tour-text")) part("data-sky-tour-text").textContent = text;
      dots?.querySelectorAll("span").forEach((d, k) => d.classList.toggle("on", k === i));
      go("prev").forEach((b) => (b.hidden = i === 0));
      go("next").forEach((b) => (b.innerHTML = i === targets.length - 1 ? b.dataset.skyFinish || "Done" : nextLabel));
      tip.hidden = false;
      go("start").forEach((b) => (b.hidden = true));
      tip.setAttribute("aria-label", title);
      place();
      if (focus) go("next")[0]?.focus({ preventScroll: true });
    };
    const end = () => {
      targets.forEach((t) => t.classList.remove("sky-tour-spot"));
      tip.hidden = true;
      go("start").forEach((b) => { b.hidden = false; b.focus({ preventScroll: true }); });
      box.dispatchEvent(new CustomEvent("sky:tour-end", { bubbles: true }));
    };
    go("next").forEach((b) => b.addEventListener("click", () => (at < targets.length - 1 ? show(at + 1, true) : end())));
    go("prev").forEach((b) => b.addEventListener("click", () => at > 0 && show(at - 1, true)));
    go("end").forEach((b) => b.addEventListener("click", end));
    go("start").forEach((b) => b.addEventListener("click", () => show(0, true)));
    tip.addEventListener("keydown", (e) => e.key === "Escape" && end());
    addEventListener("resize", () => !tip.hidden && place());
    show(+box.dataset.skyTour || 0);
  });

  // Kaydırılan ama içinde odaklanacak öğe olmayan alanlar klavyeyle kaydırılabilsin (WCAG 2.1.1)
  addEventListener("load", () => $$(".table-responsive, pre, pre > code, .overflow-auto, .fc-scroller, [style*='overflow']").forEach((el) => {
    const scrolls = el.scrollHeight > el.clientHeight + 2 || el.scrollWidth > el.clientWidth + 2;
    if (scrolls && !el.hasAttribute("tabindex") && !el.querySelector("a[href], button, input, select, textarea, [tabindex]")) {
      el.tabIndex = 0;
      if (!el.hasAttribute("aria-label") && !el.hasAttribute("role")) { el.setAttribute("role", "region"); el.setAttribute("aria-label", "Scrollable content"); }
    }
  }));

  const seen = new IntersectionObserver((list) => list.forEach((e) => e.isIntersecting && e.target.classList.add("is-seen")));
  $$(".sky-reveal").forEach((el) => seen.observe(el));

  // Yıldız puanı: data-sky-stars="n"; data-readonly yalnız gösterir (role=img). Seçilen değer data-sky-stars'a yazılır, "change" olayı yayılır
  $$("[data-sky-stars]").forEach((box) => {
    box.classList.add("sky-stars");
    box.textContent = "";
    let value = +box.dataset.skyStars || 0;
    const draw = (n) => [...box.children].forEach((b, i) => { b.classList.toggle("on", i < n); b.setAttribute?.("aria-pressed", String(i < value)); });
    if ("readonly" in box.dataset) {
      box.setAttribute("role", "img");
      box.setAttribute("aria-label", value + " out of 5");
      for (let i = 1; i <= 5; i++) box.appendChild(document.createElement("span")).textContent = "★";
      [...box.children].forEach((s, i) => s.classList.toggle("on", i < value));
      return;
    }
    box.setAttribute("role", "group");
    if (!box.hasAttribute("aria-label")) box.setAttribute("aria-label", "Rating");
    for (let i = 1; i <= 5; i++) {
      const b = box.appendChild(document.createElement("button"));
      b.type = "button";
      b.textContent = "★";
      b.ariaLabel = i + (i === 1 ? " star" : " stars");
      b.addEventListener("click", () => { value = i; box.dataset.skyStars = i; draw(i); box.dispatchEvent(new Event("change", { bubbles: true })); });
      b.addEventListener("mouseenter", () => draw(i));
      b.addEventListener("focus", () => draw(i));
    }
    box.addEventListener("mouseleave", () => draw(value));
    box.addEventListener("focusout", () => draw(value));
    draw(value);
  });

  // İkon kütüphanesi: [data-sky-icons] içindeki <script type="application/json">{"solid":[…],"brands":[…]}</script>
  // listesinden döşeme çizer; tıklayınca <i> işaretlemesini panoya kopyalar. Aramak için data-sky-find="[data-sky-icons] .sky-icon"
  $$("[data-sky-icons]").forEach((box) => {
    const data = JSON.parse(box.querySelector("script").textContent);
    const frag = document.createDocumentFragment();
    Object.entries(data).forEach(([style, names]) => names.forEach((n) => {
      const cls = (style === "brands" ? "fa-brands" : "fa") + " fa-" + n;
      const b = document.createElement("button");
      b.type = "button";
      b.className = "sky-icon sky-icon-tile";
      b.title = "Copy " + cls;
      b.innerHTML = `<i class="${cls}" aria-hidden="true"></i><small>${n}</small>`;
      b.addEventListener("click", () => {
        navigator.clipboard?.writeText(`<i class="${cls}" aria-hidden="true"></i>`).catch(() => {});
        const label = b.querySelector("small");
        label.textContent = "Copied";
        setTimeout(() => (label.textContent = n), 1200);
      });
      frag.append(b);
    }));
    box.append(frag);
  });

  // Renk seçici: <input type="color" data-sky-color="#hex #hex …"> temalı bir açılır panel olur: hazır renkler, hex alanı
  // ve tarayıcının tam seçicisini açan düğme. Değer yine input'ta kalır; input/change olayları yayılır
  $$("input[type=color][data-sky-color]").forEach((input) => {
    const presets = (input.dataset.skyColor || "#2f6fd6 #1f73a3 #0f766e #2e7d40 #9a5b12 #c2410c #b8342c #be185d #6f46a0 #4b5563 #111318 #f4f4f5").trim().split(/\s+/);
    const wrap = document.createElement("div");
    wrap.className = "sky-color dropdown";
    input.before(wrap);
    const label = (input.id && document.querySelector(`label[for="${input.id}"]`)?.textContent.trim()) || input.getAttribute("aria-label") || "Color";
    wrap.innerHTML = `<button type="button" class="sky-color-btn form-control" data-bs-toggle="dropdown" data-bs-auto-close="outside" aria-expanded="false" aria-label="${label}">`
      + '<span class="sky-color-chip"></span><span class="sky-color-hex"></span><i class="fa fa-chevron-down ms-auto small" aria-hidden="true"></i></button>'
      + '<div class="dropdown-menu sky-color-menu"><div class="sky-color-grid">'
      + presets.map((c) => `<button type="button" class="sky-color-swatch" style="--c:${c}" data-c="${c}" aria-label="${c}"></button>`).join("")
      + '</div><div class="input-group input-group-sm mt-2"><span class="input-group-text">#</span><input class="form-control" maxlength="6" spellcheck="false" aria-label="Hex value">'
      + '<button class="btn btn-outline-secondary" type="button" aria-label="More colors"><i class="fa fa-eye-dropper" aria-hidden="true"></i></button></div></div>';
    wrap.append(input);
    input.classList.add("sky-color-native");
    input.tabIndex = -1;
    const btn = wrap.querySelector(".sky-color-btn"), hex = wrap.querySelector(".input-group input");
    const show = () => {
      const c = input.value.toLowerCase();
      btn.style.setProperty("--c", c);
      wrap.querySelector(".sky-color-hex").textContent = c;
      if (document.activeElement !== hex) hex.value = c.slice(1);
      wrap.querySelectorAll(".sky-color-swatch").forEach((s) => s.setAttribute("aria-pressed", String(s.dataset.c.toLowerCase() === c)));
    };
    const set = (c) => {
      input.value = c;
      show();
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    };
    wrap.querySelectorAll(".sky-color-swatch").forEach((s) => s.addEventListener("click", () => { set(s.dataset.c); bootstrap.Dropdown.getOrCreateInstance(btn).hide(); }));
    hex.addEventListener("input", () => /^[0-9a-f]{6}$/i.test(hex.value) && set("#" + hex.value));
    wrap.querySelector(".input-group .btn").addEventListener("click", () => (input.showPicker ? input.showPicker() : input.click()));
    input.addEventListener("input", show);
    show();
  });
  on("[data-sky-range]", "input", (el) => (document.querySelector(`label[for="${el.id}"] output`).textContent = el.value));
  on("[data-sky-otp] input", "input", (el) => el.value && el.nextElementSibling?.focus());
  $$("input[data-indeterminate]").forEach((el) => (el.indeterminate = true));
  // Fiyat dönemi: <input data-sky-price="m|y"> seçilince kapsayıcıdaki [data-m]/[data-y] metinleri değişir
  on("[data-sky-price]", "change", (input) => {
    const scope = input.closest("section") || document;
    scope.querySelectorAll("[data-m][data-y]").forEach((el) => { el.textContent = el.dataset[input.dataset.skyPrice]; });
  });
  // Kopyala: <button data-sky-copy="#input"> hedefin değerini/metnini panoya alır, ikonu kısa süre ✓ yapar
  on("[data-sky-copy]", "click", (btn) => {
    const el = document.querySelector(btn.dataset.skyCopy);
    if (!el) return;
    navigator.clipboard?.writeText(el.value ?? el.textContent).catch(() => {});
    const old = btn.innerHTML;
    btn.innerHTML = '<i class="fa fa-check" aria-hidden="true"></i>';
    setTimeout(() => (btn.innerHTML = old), 1200);
  });
  // Görsel değiştirme: <button data-sky-swap="#hedef-img" data-src="..."> (ürün galerisi küçük resimleri)
  on("[data-sky-swap]", "click", (btn) => {
    const target = document.querySelector(btn.dataset.skySwap);
    if (!target) return;
    target.src = btn.dataset.src;
    btn.parentElement.querySelectorAll("[data-sky-swap]").forEach((b) => b.classList.toggle("is-active", b === btn));
  });
  // Sayı adımlayıcı: .input-group içinde <button data-sky-step="-1|1">
  on("[data-sky-step]", "click", (btn) => {
    const input = btn.parentElement.querySelector("input[type=number]");
    if (!input) return;
    +btn.dataset.skyStep > 0 ? input.stepUp() : input.stepDown();
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  // Şifre göster/gizle: <div class="sky-pw"><input type="password"><button data-sky-pw></button></div>
  on("[data-sky-pw]", "click", (btn) => {
    const input = btn.parentElement.querySelector("input"), show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.setAttribute("aria-pressed", show);
    btn.querySelector("i")?.classList.replace(show ? "fa-eye" : "fa-eye-slash", show ? "fa-eye-slash" : "fa-eye");
  });

  // Kırpma: <img id="crop"> + [data-sky-crop] = oran | free | rotate-l | rotate-r | flip-h | flip-v | zoom-in | zoom-out | reset | save ; önizleme .sky-crop-preview
  const img = document.getElementById("crop");
  if (img && window.Cropper) {
    let sx = 1, sy = 1;
    const cropper = new Cropper(img, { viewMode: 1, checkCrossOrigin: false, checkOrientation: false, preview: ".sky-crop-preview" }); // dosyadan (file://) açılınca XHR denemesin
    const ops = {
      free: () => cropper.setAspectRatio(NaN), "rotate-l": () => cropper.rotate(-90), "rotate-r": () => cropper.rotate(90),
      "flip-h": () => cropper.scaleX((sx = -sx)), "flip-v": () => cropper.scaleY((sy = -sy)), "zoom-in": () => cropper.zoom(0.1), "zoom-out": () => cropper.zoom(-0.1), reset: () => cropper.reset(),
      save: () => {
        const canvas = cropper.getCroppedCanvas({ maxWidth: 480 });
        if (!canvas) return;
        canvas.className = "rounded-3 mw-100";
        document.getElementById("crop-out").replaceChildren(canvas);
      },
    };
    on("[data-sky-crop]", "click", (el) => (ops[el.dataset.skyCrop] || (() => cropper.setAspectRatio(Number(el.dataset.skyCrop))))());
  }
  if (window.Sortable) $$(".sky-nest").forEach((el) => Sortable.create(el, { group: "sky", animation: 150, fallbackOnBody: true }));
  // Sürüklenebilir bloklar: <div data-sky-sortable="grup"> içindeki öğeler .sky-drag tutamağıyla taşınır
  // Taşıma sonrası: [data-sky-sort-count] rozetleri liste uzunluğunu, [data-sky-sort-index] öğeleri sırayı gösterir
  const recount = (list) => {
    if (!list) return;
    const scope = list.closest("[data-sky-sort-scope]") || list.parentElement;
    scope.querySelectorAll("[data-sky-sort-count]").forEach((b) => (b.textContent = list.children.length));
    [...list.children].forEach((item, i) => item.querySelectorAll("[data-sky-sort-index]").forEach((n) => (n.textContent = i + 1)));
  };
  if (window.Sortable) $$("[data-sky-sortable]").forEach((el) => Sortable.create(el, {
    group: el.dataset.skySortable || null, handle: ".sky-drag", animation: 180, ghostClass: "sky-drag-ghost",
    onEnd: (e) => { recount(e.from); if (e.to !== e.from) recount(e.to); },
  }));
  // Klavyeyle taşıma: tutamak odaklanır; Boşluk/Enter al-bırak, ↑↓ sıra, ←→ aynı gruptaki komşu liste (tek listede sıra), Esc geri al
  const live = document.createElement("div");
  live.className = "visually-hidden"; live.setAttribute("aria-live", "assertive");
  document.body.append(live);
  const say = (t) => { live.textContent = ""; setTimeout(() => (live.textContent = t), 30); };
  const itemOf = (h) => [...h.closest("[data-sky-sortable]").children].find((c) => c.contains(h));
  const labelOf = (item) => (item.querySelector("a, strong, h3, .fw-semibold")?.textContent || item.textContent).trim().replace(/\s+/g, " ").slice(0, 60);
  const listName = (list) => (list.closest("[data-sky-sort-scope]")?.querySelector("strong")?.textContent || "list").trim();
  $$("[data-sky-sortable] .sky-drag").forEach((h) => {
    h.removeAttribute("aria-hidden");
    h.tabIndex = 0;
    h.setAttribute("role", "button");
    h.setAttribute("aria-pressed", "false");
    h.setAttribute("aria-label", "Move " + labelOf(itemOf(h)) + ". Press Space to pick up, arrows to move.");
  });
  let held = null; // { item, handle, home, next }
  const drop = (cancel) => {
    const { item, handle, home, next } = held;
    const from = item.parentElement;
    if (cancel) home.insertBefore(item, next);
    item.classList.remove("is-grabbed");
    handle.setAttribute("aria-pressed", "false");
    recount(from); recount(home);
    handle.focus();
    const list = item.parentElement;
    say(cancel ? "Move cancelled." : `Dropped at position ${[...list.children].indexOf(item) + 1} of ${list.children.length} in ${listName(list)}.`);
    held = null;
  };
  document.addEventListener("keydown", (e) => {
    const h = e.target.closest?.("[data-sky-sortable] .sky-drag");
    if (!h) return;
    if (e.key === " " || e.key === "Enter") {
      e.preventDefault();
      if (held) return drop(false);
      const item = itemOf(h);
      held = { item, handle: h, home: item.parentElement, next: item.nextElementSibling };
      item.classList.add("is-grabbed");
      h.setAttribute("aria-pressed", "true");
      return say(`Picked up ${labelOf(item)}. Use the arrow keys to move, Space to drop, Escape to cancel.`);
    }
    if (!held) return;
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); return drop(true); }
    const { item } = held;
    const list = item.parentElement;
    const lists = [...$$(`[data-sky-sortable="${list.dataset.skySortable}"]`)];
    const across = lists.length > 1 && (e.key === "ArrowLeft" || e.key === "ArrowRight");
    const step = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[e.key];
    if (!step) return;
    e.preventDefault();
    if (across) {
      const target = lists[lists.indexOf(list) + step];
      if (!target) return;
      const at = Math.min([...list.children].indexOf(item), target.children.length);
      target.insertBefore(item, target.children[at] || null);
      recount(list); recount(target);
    } else if (step < 0 && item.previousElementSibling) list.insertBefore(item, item.previousElementSibling);
    else if (step > 0 && item.nextElementSibling) list.insertBefore(item.nextElementSibling, item);
    else return;
    held.handle.focus();
    const now = item.parentElement;
    say(`Position ${[...now.children].indexOf(item) + 1} of ${now.children.length} in ${listName(now)}.`);
  });
  // Harita: <div id="..." data-sky-map="markers|regions|lines" data-values='{"US":38}'>
  const cities = [{ name: "İstanbul", coords: [41.01, 28.97] }, { name: "Tokyo", coords: [35.68, 139.69] }, { name: "New York", coords: [40.71, -74.0] }, { name: "London", coords: [51.51, -0.13] }, { name: "São Paulo", coords: [-23.55, -46.63] }, { name: "Sydney", coords: [-33.87, 151.21] }];
  const accent = () => getComputedStyle(document.documentElement).getPropertyValue("--sky-accent").trim();
  if (window.jsVectorMap) $$("[data-sky-map]").forEach((el, i) => {
    if (!el.id) el.id = "sky-map-" + i;
    const kind = el.dataset.skyMap || "markers", values = el.dataset.values ? JSON.parse(el.dataset.values) : null;
    new jsVectorMap({
      selector: "#" + el.id, map: "world", backgroundColor: "transparent", zoomButtons: kind !== "mini", zoomOnScroll: false,
      regionStyle: { initial: { fill: "#7686a3", fillOpacity: kind === "regions" ? 0.35 : 1 }, hover: { fillOpacity: 0.8 } },
      markers: kind === "regions" ? [] : cities, markerStyle: { initial: { fill: accent(), stroke: "#fff", r: 6 } },
      lines: kind === "lines" ? cities.slice(1).map((c) => ({ from: "İstanbul", to: c.name })) : [],
      lineStyle: { stroke: accent(), strokeWidth: 1.5, strokeDasharray: "6 3 6" },
      series: values ? { regions: [{ attribute: "fill", scale: { low: "#c7d8ef", high: accent() }, values }] } : {},
    });
  });
  window.hljs?.highlightAll();

  $$("[data-sky-countdown]").forEach((box) => {
    const end = Date.now() + box.dataset.skyCountdown * 864e5;
    const tick = () => {
      let s = Math.max(0, Math.floor((end - Date.now()) / 1000));
      box.innerHTML = [["days", 86400], ["hours", 3600], ["min", 60], ["sec", 1]]
        .map(([label, size]) => { const v = Math.floor(s / size); s %= size; return `<div><div class="fs-1 fw-bold">${v}</div>${label}</div>`; })
        .join("");
    };
    tick();
    setInterval(tick, 1000);
  });
  // ---- Aranabilir seçim: <select data-sky-select[="tags"]> (Select2 benzeri, kütüphanesiz) ----
  // <option data-avatar="media/web/avatar-1.jpg" data-icon="fa-flag" data-desc="…">, <optgroup>, data-placeholder, data-clear
  let selectSeq = 0;
  $$("select[data-sky-select]").forEach((sel) => {
    const multi = sel.multiple, tags = sel.dataset.skySelect === "tags", id = "sky-sel-" + ++selectSeq;
    const box = document.createElement("div");
    box.className = "sky-select" + (sel.classList.contains("form-select-sm") ? " is-sm" : sel.classList.contains("form-select-lg") ? " is-lg" : "");
    const ctl = document.createElement("div");
    ctl.className = "sky-select-control form-select";
    ctl.tabIndex = sel.disabled ? -1 : 0;
    ctl.setAttribute("role", "combobox");
    ctl.setAttribute("aria-haspopup", "listbox");
    ctl.setAttribute("aria-expanded", "false");
    ctl.setAttribute("aria-controls", id);
    const label = sel.id && document.querySelector(`label[for="${sel.id}"]`);
    if (label) { label.id ||= id + "-l"; ctl.setAttribute("aria-labelledby", label.id); label.htmlFor = ""; label.addEventListener("click", () => ctl.focus()); }
    else if (sel.getAttribute("aria-label")) ctl.setAttribute("aria-label", sel.getAttribute("aria-label"));
    if (sel.disabled) box.classList.add("is-disabled");
    const menu = document.createElement("div");
    menu.className = "sky-select-menu";
    const search = document.createElement("input");
    search.className = "form-control form-control-sm";
    search.type = "search";
    search.placeholder = tags ? "Search or add…" : "Search…";
    search.setAttribute("aria-label", "Search options");
    const list = document.createElement("ul");
    list.className = "sky-select-list";
    list.id = id;
    list.setAttribute("role", "listbox");
    if (multi) list.setAttribute("aria-multiselectable", "true");
    menu.append(search, list);
    box.append(ctl, menu);
    sel.after(box);
    sel.classList.add("sky-select-native");
    sel.tabIndex = -1;
    sel.setAttribute("aria-hidden", "true");

    const face = (o) => {
      const d = o.dataset, out = document.createDocumentFragment();
      if (d.avatar) { const i = document.createElement("img"); i.src = d.avatar; i.alt = ""; i.className = "sky-select-avatar"; out.append(i); }
      else if (d.icon) { const i = document.createElement("i"); i.className = "fa " + d.icon + " sky-select-icon"; i.setAttribute("aria-hidden", "true"); out.append(i); }
      const t = document.createElement("span"); t.className = "sky-select-text"; t.textContent = o.text; out.append(t);
      return out;
    };
    const render = () => {
      const chosen = [...sel.selectedOptions].filter((o) => o.value !== "");
      ctl.replaceChildren();
      if (!chosen.length) { const p = document.createElement("span"); p.className = "sky-select-placeholder"; p.textContent = sel.dataset.placeholder || "Select…"; ctl.append(p); }
      else if (multi) chosen.forEach((o) => {
        const chip = document.createElement("span");
        chip.className = "sky-select-chip";
        chip.append(face(o));
        const x = document.createElement("button");
        x.type = "button"; x.className = "sky-select-x"; x.setAttribute("aria-label", "Remove " + o.text); x.innerHTML = "&times;";
        x.addEventListener("click", (e) => { e.stopPropagation(); o.selected = false; changed(); });
        chip.append(x);
        ctl.append(chip);
      });
      else ctl.append(face(chosen[0]));
      if ("clear" in sel.dataset && chosen.length) {
        const c = document.createElement("button");
        c.type = "button"; c.className = "sky-select-clear"; c.setAttribute("aria-label", "Clear selection"); c.innerHTML = "&times;";
        c.addEventListener("click", (e) => { e.stopPropagation(); [...sel.options].forEach((o) => (o.selected = false)); if (!multi) sel.selectedIndex = -1; changed(); });
        ctl.append(c);
      }
    };
    let active = -1;
    const items = () => [...list.querySelectorAll('[role="option"]')];
    const highlight = (i) => {
      const all = items(); if (!all.length) return;
      active = (i + all.length) % all.length;
      all.forEach((li, k) => li.classList.toggle("is-active", k === active));
      ctl.setAttribute("aria-activedescendant", all[active].id);
      all[active].scrollIntoView({ block: "nearest" });
    };
    const fill = () => {
      const q = search.value.trim().toLocaleLowerCase("tr");
      list.replaceChildren();
      let n = 0;
      const add = (o) => {
        if (o.value === "" || (q && !o.text.toLocaleLowerCase("tr").includes(q))) return;
        const li = document.createElement("li");
        li.id = id + "-o" + n++;
        li.setAttribute("role", "option");
        li.setAttribute("aria-selected", o.selected);
        if (o.disabled) li.setAttribute("aria-disabled", "true");
        li.append(face(o));
        if (o.dataset.desc) { const s = document.createElement("small"); s.className = "sky-select-desc"; s.textContent = o.dataset.desc; li.querySelector(".sky-select-text").append(s); }
        li.addEventListener("mousedown", (e) => e.preventDefault());
        li.addEventListener("click", () => pick(o));
        li._opt = o;
        list.append(li);
      };
      [...sel.children].forEach((c) => {
        if (c.tagName === "OPTGROUP") {
          const kids = [...c.children].filter((o) => !q || o.text.toLocaleLowerCase("tr").includes(q));
          if (!kids.length) return;
          const h = document.createElement("li"); h.className = "sky-select-group"; h.setAttribute("role", "presentation"); h.textContent = c.label; list.append(h);
          kids.forEach(add);
        } else add(c);
      });
      if (tags && q && ![...sel.options].some((o) => o.text.toLocaleLowerCase("tr") === q)) {
        const li = document.createElement("li");
        li.id = id + "-new"; li.setAttribute("role", "option"); li.className = "sky-select-new";
        li.textContent = `Add "${search.value.trim()}"`;
        li.addEventListener("mousedown", (e) => e.preventDefault());
        li.addEventListener("click", create);
        list.append(li);
      }
      if (!list.children.length) { const e = document.createElement("li"); e.className = "sky-select-empty"; e.textContent = "No results"; list.append(e); }
      highlight(Math.max(0, items().findIndex((li) => li._opt?.selected)));
    };
    const changed = () => { render(); if (box.classList.contains("is-open")) fill(); sel.dispatchEvent(new Event("change", { bubbles: true })); };
    const create = () => {
      const v = search.value.trim(); if (!v) return;
      sel.add(new Option(v, v, true, true)); search.value = ""; changed();
    };
    const pick = (o) => {
      if (o.disabled) return;
      if (multi) o.selected = !o.selected; else { o.selected = true; close(); }
      changed();
      if (multi) search.focus();
    };
    const open = () => {
      if (sel.disabled || box.classList.contains("is-open")) return;
      $$(".sky-select.is-open").forEach((b) => b !== box && b._close());
      box.classList.add("is-open"); ctl.setAttribute("aria-expanded", "true");
      const r = ctl.getBoundingClientRect();
      box.classList.toggle("is-up", innerHeight - r.bottom < 300 && r.top > 300);
      search.value = ""; fill(); search.focus();
    };
    const close = (focus = true) => {
      box.classList.remove("is-open"); ctl.setAttribute("aria-expanded", "false"); ctl.removeAttribute("aria-activedescendant");
      if (focus) ctl.focus();
    };
    box._close = () => close(false);
    ctl.addEventListener("click", () => (box.classList.contains("is-open") ? close() : open()));
    ctl.addEventListener("keydown", (e) => {
      if (["Enter", " ", "ArrowDown"].includes(e.key)) { e.preventDefault(); open(); }
      if (e.key === "Backspace" && multi) { const last = [...sel.selectedOptions].pop(); if (last) { last.selected = false; changed(); } }
    });
    search.addEventListener("input", fill);
    search.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); highlight(active + (e.key === "ArrowDown" ? 1 : -1)); }
      else if (e.key === "Enter") { e.preventDefault(); const li = items()[active]; if (li?._opt) pick(li._opt); else if (li) create(); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
      else if (e.key === "Tab") close(false);
    });
    document.addEventListener("click", (e) => !box.contains(e.target) && box.classList.contains("is-open") && close(false));
    sel.addEventListener("kp:refresh", render);
    render();
  });

  // ---- Giriş maskesi: <input data-sky-mask="phone|tr-phone|card|date|time|iban|zip|tax|9999-AA"> ----
  // 9 = rakam, A = harf, * = harf veya rakam; diğer karakterler sabit
  const masks = { phone: "(999) 999-9999", "tr-phone": "0 (999) 999 99 99", card: "9999 9999 9999 9999", date: "99/99/9999", time: "99:99",
    iban: "AA99 9999 9999 9999 9999 9999 99", zip: "99999", tax: "99-9999999", expiry: "99/99", cvc: "999" };
  $$("input[data-sky-mask]").forEach((input) => {
    const pattern = masks[input.dataset.skyMask] || input.dataset.skyMask;
    const ok = (p, c) => (p === "9" ? /\d/.test(c) : p === "A" ? /\p{L}/u.test(c) : p === "*" ? /[\p{L}\d]/u.test(c) : false);
    input.placeholder ||= pattern.replace(/9/g, "_").replace(/A|\*/g, "_");
    input.inputMode = /^[9\W]+$/.test(pattern) ? "numeric" : "text";
    input.maxLength = pattern.length;
    const apply = () => {
      const raw = [...input.value].filter((c) => /[\p{L}\d]/u.test(c));
      let out = "", k = 0;
      for (const p of pattern) {
        if (k >= raw.length) break;
        if ("9A*".includes(p)) { while (k < raw.length && !ok(p, raw[k])) k++; if (k < raw.length) out += /A/.test(p) ? raw[k++].toUpperCase() : raw[k++]; }
        else out += p;
      }
      input.value = out;
      input.classList.toggle("is-complete", out.length === pattern.length);
    };
    input.addEventListener("input", (e) => { if (e.inputType?.startsWith("delete")) return; apply(); });
    input.addEventListener("blur", apply);
    if (input.value) apply();
  });

  // ---- Dosya bırakma: <label data-sky-drop> içinde <input type="file"> → önizleme, ilerleme, kaldırma (Dropzone benzeri) ----
  // data-max="5" (MB), data-sky-drop-list="#id" (liste başka yerde ise), data-simulate (yükleme ilerlemesini canlandırır)
  const bytes = (n) => (n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(0) + " KB" : (n / 1048576).toFixed(1) + " MB");
  const fileIcon = (f) => (/^image\//.test(f.type) ? "fa-file-image" : /pdf$/.test(f.type) ? "fa-file-pdf" : /sheet|excel|csv/.test(f.type + f.name) ? "fa-file-excel"
    : /word|document/.test(f.type) ? "fa-file-word" : /zip|compressed/.test(f.type) ? "fa-file-zipper" : /video/.test(f.type) ? "fa-file-video" : "fa-file");
  $$("[data-sky-drop]").forEach((zone) => {
    const input = zone.querySelector('input[type="file"]');
    let list = zone.dataset.skyDropList && document.querySelector(zone.dataset.skyDropList);
    if (!list) { list = document.createElement("ul"); list.className = "sky-drop-list"; zone.after(list); }
    list.setAttribute("aria-live", "polite");
    const max = (+zone.dataset.max || 0) * 1048576;
    const take = (files) => {
      if (!input.multiple) list.replaceChildren();
      [...files].forEach((f) => {
        const li = document.createElement("li");
        li.className = "sky-drop-item";
        const thumb = document.createElement("span");
        thumb.className = "sky-drop-thumb";
        if (/^image\//.test(f.type) && !(max && f.size > max)) { const img = document.createElement("img"); img.alt = ""; img.src = URL.createObjectURL(f); img.onload = () => URL.revokeObjectURL(img.src); thumb.append(img); }
        else thumb.innerHTML = `<i class="fa ${fileIcon(f)}" aria-hidden="true"></i>`;
        const body = document.createElement("div");
        body.className = "sky-drop-body";
        const name = document.createElement("strong"); name.textContent = f.name;
        const meta = document.createElement("small");
        const bar = document.createElement("div"); bar.className = "progress"; bar.setAttribute("role", "progressbar"); bar.setAttribute("aria-label", "Upload " + f.name);
        const fillBar = document.createElement("div"); fillBar.className = "progress-bar"; bar.append(fillBar);
        body.append(name, meta, bar);
        const rm = document.createElement("button");
        rm.type = "button"; rm.className = "btn btn-sm sky-drop-remove"; rm.setAttribute("aria-label", "Remove " + f.name);
        rm.innerHTML = '<i class="fa fa-xmark" aria-hidden="true"></i>';
        rm.addEventListener("click", () => li.remove());
        li.append(thumb, body, rm);
        list.append(li);
        if (max && f.size > max) { li.classList.add("is-error"); meta.textContent = `${bytes(f.size)} · larger than ${zone.dataset.max} MB`; bar.remove(); return; }
        let p = "simulate" in zone.dataset ? 0 : 100;
        const step = () => {
          fillBar.style.width = p + "%"; bar.setAttribute("aria-valuenow", p);
          meta.textContent = p < 100 ? `${bytes(f.size)} · ${p}%` : `${bytes(f.size)} · Uploaded`;
          if (p >= 100) { li.classList.add("is-done"); return; }
          p = Math.min(100, p + 8 + Math.round(Math.random() * 18)); setTimeout(step, 180);
        };
        step();
      });
    };
    ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.add("is-over"); }));
    ["dragleave", "drop"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.remove("is-over"); }));
    zone.addEventListener("drop", (e) => take(e.dataTransfer.files));
    input.addEventListener("change", () => take(input.files));
  });

  // ---- Çift tutamaçlı aralık: <div data-sky-range="dual" data-prefix="$" data-suffix=""> içinde iki input[type=range] + [data-sky-range-out] ----
  $$('[data-sky-range="dual"]').forEach((box) => {
    const [a, b] = box.querySelectorAll('input[type="range"]');
    const out = box.querySelector("[data-sky-range-out]") || document.querySelector(`[data-sky-range-out="#${box.id}"]`);
    const fmt = (v) => (box.dataset.prefix || "") + (+v).toLocaleString("en-US") + (box.dataset.suffix || "");
    const draw = (moved) => {
      const gap = +(box.dataset.gap || 0);
      if (+b.value - +a.value < gap) moved === a ? (a.value = +b.value - gap) : (b.value = +a.value + gap);
      const min = +a.min, span = +a.max - min;
      box.style.setProperty("--from", ((a.value - min) / span) * 100 + "%");
      box.style.setProperty("--to", ((b.value - min) / span) * 100 + "%");
      if (out) out.textContent = fmt(a.value) + " – " + fmt(b.value);
      a.setAttribute("aria-valuetext", fmt(a.value)); b.setAttribute("aria-valuetext", fmt(b.value));
    };
    a.addEventListener("input", () => draw(a));
    b.addEventListener("input", () => draw(b));
    draw();
  });

  // ---- İçerik kaydırıcı: <div data-sky-slider data-per="3" data-autoplay="4000" data-center> içinde .sky-slider-track > öğeler (slick benzeri) ----
  $$("[data-sky-slider]").forEach((box) => {
    const track = box.querySelector(".sky-slider-track");
    const slides = [...track.children];
    if (box.dataset.per) box.style.setProperty("--per", box.dataset.per);
    track.tabIndex = 0;
    track.setAttribute("role", "region");
    track.setAttribute("aria-roledescription", "carousel");
    track.setAttribute("aria-label", box.dataset.label || "Slides");
    const per = () => Math.max(1, Math.round(track.clientWidth / (slides[0]?.getBoundingClientRect().width || 1)));
    const pages = () => Math.max(1, Math.ceil(slides.length - per() + 1));
    const at = () => { const w = slides[1] ? slides[1].offsetLeft - slides[0].offsetLeft : track.clientWidth; return Math.round(track.scrollLeft / w); };
    const go = (i) => {
      const n = "center" in box.dataset ? slides.length : pages();
      i = (i + n) % n;
      const s = slides[i];
      track.scrollTo({ left: "center" in box.dataset ? s.offsetLeft - (track.clientWidth - s.offsetWidth) / 2 : s.offsetLeft - slides[0].offsetLeft, behavior: "smooth" });
    };
    const nav = document.createElement("div");
    nav.className = "sky-slider-nav";
    const mk = (dir) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "sky-slider-btn is-" + dir; b.setAttribute("aria-label", dir === "prev" ? "Previous slide" : "Next slide");
      b.innerHTML = `<i class="fa fa-chevron-${dir === "prev" ? "left" : "right"}" aria-hidden="true"></i>`;
      b.addEventListener("click", () => go(current + (dir === "prev" ? -1 : 1)));
      return b;
    };
    const dots = document.createElement("div");
    dots.className = "sky-slider-dots";
    if (!("noArrows" in box.dataset)) box.append(mk("prev"), mk("next"));
    if (!("noDots" in box.dataset)) box.append(dots);
    let current = 0;
    const center = () => {
      const mid = track.scrollLeft + track.clientWidth / 2;
      return slides.reduce((best, s, i) => (Math.abs(s.offsetLeft + s.offsetWidth / 2 - mid) < Math.abs(slides[best].offsetLeft + slides[best].offsetWidth / 2 - mid) ? i : best), 0);
    };
    const sync = () => {
      current = "center" in box.dataset ? center() : Math.min(at(), pages() - 1);
      const n = "center" in box.dataset ? slides.length : pages();
      if (dots.children.length !== n) dots.replaceChildren(...Array.from({ length: n }, (_, i) => {
        const d = document.createElement("button"); d.type = "button"; d.setAttribute("aria-label", "Go to slide " + (i + 1)); d.addEventListener("click", () => go(i)); return d;
      }));
      [...dots.children].forEach((d, i) => d.setAttribute("aria-current", i === current));
      slides.forEach((s, i) => s.classList.toggle("is-current", i === current));
    };
    let t;
    track.addEventListener("scroll", () => { clearTimeout(t); t = setTimeout(sync, 60); });
    track.addEventListener("keydown", (e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); go(current + (e.key === "ArrowRight" ? 1 : -1)); } });
    addEventListener("resize", sync);
    sync();
    if ("center" in box.dataset) requestAnimationFrame(() => go(Math.floor(slides.length / 2)));
    const ms = +box.dataset.autoplay;
    if (ms && !window.sky?.theme.reduced()) {
      let timer = setInterval(() => go(current + 1), ms);
      const stop = () => clearInterval(timer), start = () => { stop(); timer = setInterval(() => go(current + 1), ms); };
      box.addEventListener("mouseenter", stop); box.addEventListener("mouseleave", start);
      box.addEventListener("focusin", stop); box.addEventListener("focusout", start);
    }
  });
});


/* ============================================================================
   SkyUI Pro Interactive Behaviors (Basalt-Inspired Workspace Controls)
   ============================================================================ */
document.addEventListener("DOMContentLoaded", () => {
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  // 1. Selectable KPI Cards & Filter Chips: [data-sky-pick] group
  $$("[data-sky-pick]").forEach((group) => {
    const items = $$("[data-sky-pick-item]", group);
    const targetSel = group.dataset.skyPickTarget;
    items.forEach((btn) => {
      btn.addEventListener("click", () => {
        items.forEach((x) => {
          x.classList.toggle("is-active", x === btn);
          x.setAttribute("aria-pressed", String(x === btn));
        });
        const val = btn.dataset.skyPickItem;
        if (targetSel) {
          $$(targetSel).forEach((row) => {
            row.hidden = !!val && row.dataset.skyTag !== val && !(row.dataset.skyTag || "").split(" ").includes(val);
          });
        }
      });
    });
  });

  // 2. AI Studio Pill Parameter Groups: [data-sky-pills]
  $$("[data-sky-pills]").forEach((group) => {
    const btns = $$(".sky-pill-btn", group);
    btns.forEach((b) => {
      b.addEventListener("click", () => {
        btns.forEach((x) => {
          x.classList.toggle("is-active", x === b);
          x.setAttribute("aria-pressed", String(x === b));
        });
        const out = group.dataset.skyPillsOut && document.querySelector(group.dataset.skyPillsOut);
        if (out && b.dataset.cost) out.textContent = b.dataset.cost;
      });
    });
  });

  // 3. Editable BI Board: [data-sky-bi]
  $$("[data-sky-bi]").forEach((board) => {
    const grid = board.querySelector("[data-sky-bi-grid]");
    const editBtn = board.querySelector('[data-sky-bi-act="toggle"]');
    const banner = board.querySelector("[data-sky-bi-banner]");
    const sizeMap = { S: "col-md-6 col-xl-3", M: "col-md-6 col-xl-4", Half: "col-xl-6", Featured: "col-xl-8" };
    let editing = board.dataset.skyBi === "edit";

    const syncEdit = () => {
      board.classList.toggle("is-editing", editing);
      if (banner) banner.hidden = !editing;
      $$(".sky-bi-widget", grid).forEach((w) => w.classList.toggle("is-editing", editing));
      $$("[data-sky-bi-ctrl]", grid).forEach((c) => { c.hidden = !editing; });
      if (editBtn) editBtn.innerHTML = editing ? '<i class="fa fa-check" aria-hidden="true"></i> Done editing' : '<i class="fa fa-pen-to-square" aria-hidden="true"></i> Edit board';
    };

    editBtn?.addEventListener("click", () => { editing = !editing; syncEdit(); });
    board.querySelector('[data-sky-bi-act="save"]')?.addEventListener("click", () => {
      editing = false; syncEdit();
      window.skyNotify?.("Board layout saved");
    });
    board.querySelector('[data-sky-bi-act="reset"]')?.addEventListener("click", () => location.reload());

    grid?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-sky-bi-size], [data-sky-bi-move], [data-sky-bi-del]");
      if (!btn) return;
      const cell = btn.closest("[data-sky-bi-cell]");
      if (!cell) return;
      if (btn.dataset.skyBiSize) {
        const sz = btn.dataset.skyBiSize;
        cell.className = sizeMap[sz] || "col-xl-4";
        $$("[data-sky-bi-size]", cell).forEach((x) => x.classList.toggle("is-active", x === btn));
      } else if (btn.dataset.skyBiMove === "left" && cell.previousElementSibling) {
        grid.insertBefore(cell, cell.previousElementSibling);
      } else if (btn.dataset.skyBiMove === "right" && cell.nextElementSibling) {
        grid.insertBefore(cell.nextElementSibling, cell);
      } else if ("skyBiDel" in btn.dataset) {
        cell.remove();
      }
    });
    syncEdit();
  });

  // 4. Keyboard-First Review Mode: [data-sky-review]
  $$("[data-sky-review]").forEach((root) => {
    const items = $$("[data-sky-review-item]", root);
    const nums = $$("[data-sky-review-num]", root);
    const counter = root.querySelector("[data-sky-review-count]");
    const status = root.querySelector("[data-sky-review-status]");
    let idx = 0;

    const show = (i) => {
      idx = (i + items.length) % items.length;
      items.forEach((el, k) => { el.hidden = k !== idx; });
      nums.forEach((b, k) => b.classList.toggle("btn-primary", k === idx));
      nums.forEach((b, k) => b.classList.toggle("btn-outline-secondary", k !== idx));
      if (counter) counter.textContent = `${idx + 1} of ${items.length}`;
    };
    const act = (verb) => {
      if (status) {
        status.textContent = `${verb} draft #${idx + 1}`;
        status.className = "badge sky-soft sky-soft-" + (verb === "Rejected" ? "danger" : verb === "Approved" ? "success" : "info");
      }
      if (verb === "Approved" || verb === "Rejected") setTimeout(() => show(idx + 1), 350);
    };

    root.addEventListener("click", (e) => {
      const b = e.target.closest("[data-sky-review-act], [data-sky-review-num]");
      if (!b) return;
      if (b.dataset.skyReviewNum !== undefined) show(+b.dataset.skyReviewNum);
      else if (b.dataset.skyReviewAct === "prev") show(idx - 1);
      else if (b.dataset.skyReviewAct === "next") show(idx + 1);
      else act(b.dataset.skyReviewAct);
    });
    document.addEventListener("keydown", (e) => {
      if (e.target.matches("input, textarea, select, [contenteditable]")) return;
      const k = e.key.toLowerCase();
      if (k === "a") act("Approved");
      else if (k === "e") act("Editing");
      else if (k === "s") act("Sent back");
      else if (k === "r") act("Rejected");
      else if (k === "arrowright") show(idx + 1);
      else if (k === "arrowleft") show(idx - 1);
    });
    if (items.length) show(0);
  });

  // 5. Inline-Variable Prompt Runner: [data-sky-prompt-run]
  $$("[data-sky-prompt-run]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const form = btn.closest("[data-sky-prompt]");
      const out = document.querySelector(btn.dataset.skyPromptRun);
      if (!form || !out) return;
      const acct = form.querySelector('[data-var="account"]')?.value || "Briarwood Studio";
      const plan = form.querySelector('[data-var="plan"]')?.value || "Pro";
      const seats = +(form.querySelector('[data-var="seats"]')?.value || 12);
      const contact = form.querySelector('[data-var="contact"]')?.value || "Hannah Cole";
      const unit = plan === "Max" ? 58 : plan === "Pro" ? 30 : 15;
      const addSeats = 5;
      const monthly = (seats + addSeats) * unit;
      const compare = form.querySelector("[data-sky-prompt-compare]")?.checked;
      const draft = `<p class="mb-2">Hi ${contact.split(" ")[0]},</p>` +
        `<p class="mb-2">Each ${plan} seat for <strong>${acct}</strong> is <strong>$${unit}/month</strong>. Adding ${addSeats} seats brings your total to ${seats + addSeats} seats (<strong>$${monthly}/month</strong>), with $${Math.round(addSeats * unit * 0.65)} prorated for the rest of this billing cycle.</p>` +
        `<p class="mb-2">Since you are adding 5 or more seats, switching to annual billing brings ${plan} down to $${unit - 5}/seat.</p>` +
        `<p class="mb-0 text-body-secondary">Best,<br>Support team</p>`;
      out.innerHTML = compare
        ? `<div class="row g-3"><div class="col-md-6"><div class="p-3 rounded-3 border" style="background:var(--sky-surface-2)"><div class="small fw-bold mb-2 text-primary">v5 (Draft)</div>${draft}</div></div><div class="col-md-6"><div class="p-3 rounded-3 border" style="background:var(--sky-surface-2)"><div class="small fw-bold mb-2 text-body-secondary">v4 (In use)</div><p class="mb-2">Hello ${contact.split(" ")[0]},</p><p class="mb-0 text-body-secondary">Adding 5 seats on ${plan} is $${addSeats * unit}/mo extra ($${monthly}/mo total). Let us know if you would like us to apply this today.</p></div></div></div>`
        : `<div class="p-3 rounded-3 border" style="background:var(--sky-surface-2)">${draft}</div>`;
    });
  });

  // 6. Workflow Builder Simulator: [data-sky-flow-test]
  $$("[data-sky-flow-test]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const canvas = document.querySelector(btn.dataset.skyFlowTest);
      if (!canvas) return;
      const nodes = $$(".sky-flow-node", canvas);
      nodes.forEach((n) => n.classList.remove("border-success", "shadow"));
      nodes.forEach((n, i) => {
        setTimeout(() => {
          n.classList.add("border-success", "shadow");
        }, i * 380);
      });
    });
  });

  // 7. Audio Play/Pause Toggle: [data-sky-audio]
  $$("[data-sky-audio]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const playing = btn.getAttribute("aria-pressed") === "true";
      btn.setAttribute("aria-pressed", String(!playing));
      const ic = btn.querySelector("i");
      if (ic) {
        ic.classList.toggle("fa-play", playing);
        ic.classList.toggle("fa-pause", !playing);
      }
      btn.closest(".sky-card, tr, .d-flex")?.querySelector(".sky-wave")?.classList.toggle("is-live", !playing);
    });
  });
});
