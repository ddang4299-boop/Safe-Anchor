/* SafeAnchor dashboard — tiện ích nhỏ (không inline script để tuân CSP script-src 'self').
   - Vẽ biểu đồ Chart.js (tự lưu trên server) từ <figure class="chart" data-chart='{...}'>. Vẽ được => thêm lớp
     has-chart để ẩn biểu đồ CSS dự phòng; lỗi/không có JS => giữ dự phòng.
     Biểu đồ 7 ngày có ĐƯỜNG GIỚI HẠN đứt nét (plugin quotaLine) => thấy ngay ngày nào dùng vượt mức.
   - XEM CHI TIẾT KHI CẦN: bấm thẻ nhóm nội dung hoặc một lát biểu đồ tròn => mở bảng ứng dụng / trang web /
     nhật ký của đúng nhóm đó (mặc định ẩn). Không JS: thẻ là liên kết #cd-..., CSS :target vẫn mở được.
   - Thanh chọn hồ sơ con: đổi nội dung tại chỗ (không tải lại), phím ←/→/Home/End, cập nhật ?con= trên URL.
   - Đếm ngược mã ghép, chip lời nhắn, tự gửi form chọn người giám hộ, thông báo lỗi thân thiện cho HTMX.
   - CHUYỂN ĐỘNG: phần nào cuộn tới mới hiện / vẽ biểu đồ / đếm số; phần tự cập nhật mỗi 5-10 giây chỉ VÁ chỗ đổi
     (không thay cả thẻ) nên không nháy, không mất tiêu điểm bàn phím. Tắt hết khi máy bật "Giảm chuyển động".
   - Màu biểu đồ đọc từ biến --ch-*, --cat-* trong safeanchor.css; theme.js đổi sáng/tối => vẽ lại ngay. */
(function () {
  "use strict";
  document.documentElement.classList.add("js");

  var DISPLAY = "'Plus Jakarta Sans', Inter, 'Segoe UI', sans-serif";
  var LABEL_FONT = { family: DISPLAY, weight: "700", size: 12 };
  var EASE = "cubic-bezier(.2, .8, .2, 1)";
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)"), REDUCED = calm.matches;
  calm.addEventListener("change", function () { REDUCED = calm.matches; });

  // Bảng màu hiện hành (sáng hoặc tối) lấy từ CSS: một nguồn màu duy nhất cho cả trang lẫn biểu đồ
  function theme() {
    var s = getComputedStyle(document.documentElement);
    function v(name) { return s.getPropertyValue(name).trim(); }
    return {
      ink: v("--ink"), body: v("--body"), muted: v("--muted"), card: v("--card"), grid: v("--ch-grid"),
      limit: v("--ch-limit"), pill: v("--ch-pill"), tip: v("--ch-tip"), tipLine: v("--ch-tip-line"),
      today: [v("--ch-today-0"), v("--ch-today-1")],   // cột hôm nay: cam
      bar: function (name) { return [v("--ch-" + name + "-0") || v("--ch-blue-0"), v("--ch-" + name + "-1") || v("--ch-blue-1")]; },
      cat: function (key, fallback) { return v("--cat-" + key) || fallback; }
    };
  }

  function hm(m) {  // 260 -> "4h 20p" (giống bộ lọc |hm phía server)
    m = Math.round(m || 0);
    if (m < 60) return m + "p";
    var h = Math.floor(m / 60), r = m % 60;
    return h + "h" + (r ? " " + (r < 10 ? "0" : "") + r + "p" : "");
  }

  // Đường "giới hạn cho phép": một đoạn đứt nét ngang qua TỪNG cột ở mức hạn mức của ngày đó (ngày thường
  // và cuối tuần có thể khác nhau => đường có bậc), kèm nhãn ở mép trái.
  var quotaLine = {
    id: "quotaLine",
    afterDatasetsDraw: function (chart, args, opts) {
      var q = opts && opts.values;
      if (!q || !q.length) return;
      var x = chart.scales.x, y = chart.scales.y, ctx = chart.ctx, area = chart.chartArea;
      var n = q.length, step = (x.getPixelForValue(n - 1) - x.getPixelForValue(0)) / Math.max(n - 1, 1) || area.width;
      var c = chart.$theme, p = chart.$p;   // $p: tiến độ 0..1 của lần vẽ đầu => đường chạy dần từ trái sang phải
      ctx.save();
      if (p < 1) { ctx.beginPath(); ctx.rect(area.left, 0, area.width * p, chart.height); ctx.clip(); }
      ctx.setLineDash([6, 5]);
      ctx.lineWidth = 2;
      ctx.strokeStyle = c.limit;
      ctx.beginPath();
      var prev = null;
      for (var i = 0; i < n; i++) {
        if (!q[i]) { prev = null; continue; }
        var cx = x.getPixelForValue(i), py = Math.round(y.getPixelForValue(q[i])) + .5;
        var x0 = Math.max(area.left, cx - step / 2), x1 = Math.min(area.right, cx + step / 2);
        if (prev !== null && prev !== py) { ctx.moveTo(x0, prev); ctx.lineTo(x0, py); }  // bậc nối hai mức
        ctx.moveTo(x0, py); ctx.lineTo(x1, py);
        prev = py;
      }
      ctx.stroke();
      ctx.setLineDash([]);
      var first = q[0];
      if (first) {  // nhãn "Giới hạn 1h 30p" ở mép trái, ngay trên đường (cột hôm nay ở mép phải không bị che)
        var label = "Giới hạn " + hm(first);
        ctx.font = "700 11px " + DISPLAY;
        var w = ctx.measureText(label).width + 14, ly = y.getPixelForValue(first) - 22, lx = area.left + 2;
        ctx.fillStyle = c.pill;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(lx, ly, w, 18, 5); else ctx.rect(lx, ly, w, 18);
        ctx.fill();
        ctx.fillStyle = "#FFFFFF";
        ctx.textBaseline = "middle";
        ctx.fillText(label, lx + 7, ly + 9.5);
      }
      ctx.restore();
    }
  };

  // Chữ ở giữa biểu đồ tròn: tổng thời gian
  var centerText = {
    id: "centerText",
    afterDraw: function (chart, args, opts) {
      if (!opts || !opts.total) return;
      var meta = chart.getDatasetMeta(0);
      if (!meta.data.length) return;
      var c = meta.data[0], ctx = chart.ctx;
      ctx.save();
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = chart.$theme.ink;
      ctx.font = "800 21px " + DISPLAY;
      ctx.fillText(hm(opts.total * chart.$p), c.x, c.y - 8);   // tổng giờ đếm lên cùng nhịp với vòng tròn
      ctx.fillStyle = chart.$theme.muted;
      ctx.font = "600 11px Inter, sans-serif";
      ctx.fillText(opts.sub || "", c.x, c.y + 13);
      ctx.restore();
    }
  };

  function gradient(chart, colors, horizontal) {
    var a = chart.chartArea;
    if (!a) return colors[0];
    var g = horizontal ? chart.ctx.createLinearGradient(a.left, 0, a.right, 0)
                       : chart.ctx.createLinearGradient(0, a.bottom, 0, a.top);
    g.addColorStop(0, colors[0]);
    g.addColorStop(1, colors[1]);
    return g;
  }

  // Cấu hình của biểu đồ, hoặc null khi không có gì để vẽ (giữ phần dự phòng)
  function chartConfig(fig) {
    var cfg;
    if (!window.Chart) return null;
    try { cfg = JSON.parse(fig.getAttribute("data-chart")); } catch (e) { return null; }
    return (cfg.values || []).some(function (v) { return v > 0; }) ? cfg : null;
  }

  // Lần hiện đầu: cột mọc lần lượt / vòng tròn quét ra. chart.$p = tiến độ 0..1 cho đường giới hạn và số ở giữa
  function growth(kind) {
    return {
      duration: 900, easing: "easeOutQuart",
      delay: function (c) { return c.type === "data" && c.mode === "default" && kind !== "doughnut" ? c.dataIndex * 55 : 0; },
      onProgress: function (a) { if (a.chart.$p < 1) a.chart.$p = Math.min(.999, a.currentStep / a.numSteps); },
      onComplete: function (a) { if (a.chart.$p < 1) { a.chart.$p = 1; a.chart.draw(); } }   // Chart.js vẽ TRƯỚC khi báo tiến độ => vẽ thêm khung cuối cho đúng số
    };
  }

  function buildChart(fig, animate) {
    var cfg = chartConfig(fig);
    if (!cfg) return;
    var values = cfg.values, C = theme();
    var canvas = fig.querySelector("canvas");
    var old = window.Chart.getChart(canvas);
    if (old) old.destroy();
    animate = animate && !REDUCED;

    window.Chart.defaults.font.family = "Inter, 'Segoe UI', system-ui, sans-serif";
    window.Chart.defaults.color = C.muted;
    var quota = cfg.quota || null;
    var unit = cfg.unit ? " " + cfg.unit : "";
    var base = {
      responsive: true, maintainAspectRatio: false,
      animation: animate ? growth(cfg.kind) : { duration: 0 },
      transitions: { active: { animation: { duration: REDUCED ? 0 : 220 } } },
      layout: { padding: { top: 6 } },
      plugins: {
        legend: { display: false },
        tooltip: { backgroundColor: C.tip, borderColor: C.tipLine, borderWidth: 1, titleColor: "#FFFFFF", bodyColor: "#FFFFFF", padding: 12, cornerRadius: 8, displayColors: false, titleFont: LABEL_FONT, bodyFont: LABEL_FONT,
                   footerFont: { family: "Inter, sans-serif", weight: "500", size: 11 }, footerColor: "#BFD9F2",
                   callbacks: {
                     label: function (c) { return " " + (cfg.unit === "phút" ? hm(c.raw) : c.formattedValue + unit); },
                     footer: function (items) {
                       if (cfg.kind === "doughnut") return cfg.keys ? "Bấm để xem chi tiết" : "";
                       if (!quota || !items.length) return "";
                       var i = items[0].dataIndex, q = quota[i], v = values[i];
                       if (!q) return "";
                       return v > q ? "Vượt giới hạn " + hm(v - q) + " (giới hạn " + hm(q) + ")" : "Trong giới hạn " + hm(q);
                     }
                   } },
        quotaLine: { values: quota },
        centerText: {}
      }
    };
    var type, data, options;
    if (cfg.kind === "doughnut") {
      type = "doughnut";
      data = { labels: cfg.labels, datasets: [{ data: values, borderWidth: 2, borderColor: C.card,
                                                 backgroundColor: (cfg.colors || []).map(function (c, i) { return cfg.keys ? C.cat(cfg.keys[i], c) : c; }),
                                                 borderRadius: 4, hoverOffset: 8 }] };
      var total = values.reduce(function (a, b) { return a + b; }, 0);
      options = Object.assign(base, { cutout: "68%" });
      options.plugins.centerText = { total: total, sub: "7 ngày" };
      options.plugins.legend = { display: true, position: "bottom",
        labels: { usePointStyle: true, pointStyle: "rectRounded", boxWidth: 10, padding: 12, font: { family: "Inter, sans-serif", weight: "500", size: 12 }, color: C.body } };
      if (cfg.keys && cfg.kid != null) {
        // lát biểu đồ / mục chú thích = lối vào bảng chi tiết của nhóm
        options.onClick = function (evt, els) { if (els.length) openCat(String(cfg.kid), cfg.keys[els[0].index], false); };
        options.onHover = function (evt, els) { evt.native.target.style.cursor = els.length ? "pointer" : "default"; };
        options.plugins.legend.onClick = function (evt, item) { openCat(String(cfg.kid), cfg.keys[item.index], false); };
      }
    } else {
      var horizontal = cfg.kind === "hbar";
      var colors = C.bar(cfg.palette);
      var last = values.length - 1;
      type = "bar";
      data = { labels: cfg.labels, datasets: [{
        data: values, borderRadius: { topLeft: 6, topRight: 6, bottomLeft: 2, bottomRight: 2 }, borderSkipped: false,
        maxBarThickness: horizontal ? 18 : 28, barPercentage: horizontal ? 0.72 : 0.62, categoryPercentage: 0.9,
        backgroundColor: function (c) {
          var hl = !horizontal && c.dataIndex === last;   // cột cuối (hôm nay / tuần này) màu cam
          return gradient(c.chart, hl ? C.today : colors, horizontal);
        }
      }] };
      var grid = { color: C.grid, drawTicks: false };
      var qmax = quota ? Math.max.apply(null, quota.map(function (q) { return q || 0; })) : 0;
      var valueAxis = { beginAtZero: true, grid: grid, border: { display: false }, ticks: { padding: 8, maxTicksLimit: 5 },
                        suggestedMax: qmax ? qmax * 1.18 : undefined };  // chừa chỗ cho đường giới hạn + nhãn
      var catAxis = { grid: { display: false }, border: { display: false }, ticks: { font: LABEL_FONT, color: C.ink, padding: 6 } };
      options = Object.assign(base, { indexAxis: horizontal ? "y" : "x",
                                      scales: horizontal ? { x: valueAxis, y: catAxis } : { y: valueAxis, x: catAxis } });
    }
    var setup = { id: "setup", beforeInit: function (chart) { chart.$theme = C; chart.$p = animate ? 0 : 1; } };
    try {
      new window.Chart(canvas, { type: type, data: data, options: options, plugins: [setup, quotaLine, centerText] });
      fig.classList.add("has-chart");
    } catch (e) { fig.classList.remove("has-chart"); /* giữ biểu đồ CSS dự phòng */ }
  }

  function chartOf(fig) { return window.Chart.getChart(fig.querySelector("canvas")); }
  function onScreen(fig) { var r = fig.getBoundingClientRect(); return r.bottom > 0 && r.top < window.innerHeight; }

  // Dựng một biểu đồ tốn vài chục mili giây => dựng sẵn từng cái lúc trình duyệt RẢNH, không chen vào lúc đang cuộn
  var waiting = [], pumping = false;
  function buildLater(fig) {
    if (waiting.indexOf(fig) < 0) waiting.push(fig);
    if (!pumping) { pumping = true; pump(); }
  }
  function pump() {
    (window.requestIdleCallback || function (f) { setTimeout(f, 80); })(function () {
      var fig = waiting.shift();
      if (fig && fig.isConnected && !fig.closest("[hidden]")) buildChart(fig, false);
      if (waiting.length) pump(); else pumping = false;
    });
  }
  function drop(fig) { var i = waiting.indexOf(fig); if (i >= 0) waiting.splice(i, 1); }

  // Biểu đồ cuộn vào màn hình: chạy hoạt ảnh (đã dựng sẵn thì chỉ việc đưa về 0 rồi cho mọc lên)
  var chartWatch = window.IntersectionObserver && new IntersectionObserver(function (entries) {
    entries.forEach(function (en) {
      if (!en.isIntersecting) return;
      var fig = en.target, chart = chartOf(fig);
      chartWatch.unobserve(fig);
      drop(fig);
      if (!chart) { buildChart(fig, true); return; }
      if (REDUCED) return;
      chart.options.animation = growth(chartConfig(fig).kind);
      chart.$p = 0;
      chart.reset();
      chart.update();
    });
  }, { threshold: .2 });
  function initCharts(root, animate) {
    root.querySelectorAll("figure.chart[data-chart]").forEach(function (f) {
      if (f.closest("[hidden]") || !chartConfig(f)) return;  // phần đang ẩn: vẽ khi được chọn (đúng kích thước)
      if (!animate || REDUCED || !chartWatch) { buildChart(f, false); return; }
      f.classList.add("has-chart");   // giữ chỗ ngay để trang không nhảy
      chartWatch.observe(f);
      if (!onScreen(f)) buildLater(f);
    });
  }
  // Đổi sáng/tối: biểu đồ đang thấy vẽ lại ngay trong lượt đổi màu; phần ngoài màn hình để sau khi vòng tròn lan xong
  document.addEventListener("themechange", function () {
    document.querySelectorAll("figure.chart.has-chart").forEach(function (f) {
      if (f.closest("[hidden]") || !chartOf(f)) return;
      if (onScreen(f)) { if (chartWatch) chartWatch.unobserve(f); buildChart(f, false); }
      else setTimeout(buildLater, REDUCED ? 0 : 650, f);
    });
  });
  window.addEventListener("beforeprint", function () {   // in: cần đủ mọi biểu đồ, kể cả cái chưa cuộn tới
    document.querySelectorAll("figure.chart.has-chart").forEach(function (f) {
      if (f.closest("[hidden]")) return;
      if (chartWatch) chartWatch.unobserve(f);
      buildChart(f, false);
    });
  });

  // ---- xem chi tiết một nhóm nội dung (progressive disclosure) ----
  function closeCats(kid) {
    document.querySelectorAll('.cat-detail[id^="cd-' + kid + '-"]').forEach(function (x) { x.classList.remove("open"); });
    document.querySelectorAll('[data-cat^="' + kid + ':"]').forEach(function (c) { c.setAttribute("aria-expanded", "false"); });
  }
  function openCat(kid, key, toggle) {
    var d = document.getElementById("cd-" + kid + "-" + key);
    if (!d) return;
    var wasOpen = d.classList.contains("open");
    closeCats(kid);
    if (toggle && wasOpen) return;
    d.classList.add("open");
    var card = document.querySelector('[data-cat="' + kid + ":" + key + '"]');
    if (card) card.setAttribute("aria-expanded", "true");
    // Bảng đang giãn từ chiều cao 0 nên tự tính chỗ nó SẼ chiếm rồi cuộn cùng nhịp (scrollIntoView sẽ đo sai)
    var top = d.parentElement.getBoundingClientRect().top + 24, bottom = top + Math.max(d.scrollHeight, d.offsetHeight) + 52;
    var low = window.innerHeight - 90, high = 150, dy = 0;
    if (bottom > low) dy = Math.min(bottom - low, top - high);
    else if (top < high) dy = top - high;
    if (Math.abs(dy) > 4) window.scrollBy({ top: dy, behavior: REDUCED ? "auto" : "smooth" });
    try { d.focus({ preventScroll: true }); } catch (e) { /* bỏ qua */ }
  }

  // ---- thanh chọn hồ sơ con (WAI-ARIA tabs): bật/tắt mọi phần của con đó (dải số liệu + nội dung) ----
  function selectKid(id, focus) {
    var panel = document.getElementById("kid-" + id);
    if (!panel) return false;
    var dir = 1, from = -1, same = false;
    document.querySelectorAll("[data-kid-tab]").forEach(function (t, i) {
      var on = t.getAttribute("data-kid-tab") === id, was = t.getAttribute("aria-selected") === "true";
      if (was) from = i;
      if (on) { dir = from === -1 ? -1 : 1; same = was; }   // sang hồ sơ bên phải => nội dung vào từ bên phải
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
    });
    if (same) return true;
    document.querySelectorAll("[data-kid-panel]").forEach(function (p) {
      p.hidden = p.getAttribute("data-kid-panel") !== id;
      if (p.hidden) return;
      initCharts(p, true);
      p.querySelectorAll(".statbar .sb-num").forEach(function (n) { countUp(n, 600); });
      if (!REDUCED) p.animate([{ opacity: 0, transform: "translateX(" + 28 * dir + "px)" }, { opacity: 1, transform: "none" }], { duration: 420, easing: EASE });
    });
    try { history.replaceState(null, "", "?con=" + encodeURIComponent(id)); } catch (e) { /* bỏ qua */ }
    return true;
  }
  document.addEventListener("keydown", function (e) {
    var tab = e.target.closest && e.target.closest("[data-kid-tab]");
    if (!tab) return;
    var all = Array.prototype.slice.call(document.querySelectorAll("[data-kid-tab]"));
    var i = all.indexOf(tab), next = null;
    if (e.key === "ArrowRight") next = all[(i + 1) % all.length];
    else if (e.key === "ArrowLeft") next = all[(i - 1 + all.length) % all.length];
    else if (e.key === "Home") next = all[0];
    else if (e.key === "End") next = all[all.length - 1];
    if (next) { e.preventDefault(); selectKid(next.getAttribute("data-kid-tab"), true); }
  });

  // ---- bảng "Hồ sơ của con": mở khi bấm vào TÊN con (<dialog>.showModal: khóa nền, Esc để đóng) ----
  function openProfile(id, trigger) {
    var d = document.getElementById("hs-" + id);
    if (!d || typeof d.showModal !== "function") return false;   // trình duyệt cũ: để liên kết #hs-<id> + :target lo
    d._trigger = trigger || null;
    if (!d.open) d.showModal();
    var first = d.querySelector("input[type=text]");
    if (first) { first.focus(); first.select(); }
    return true;
  }
  document.addEventListener("close", function (e) {   // sự kiện close không nổi bọt => bắt ở pha capture
    var d = e.target;
    if (d.matches && d.matches("dialog.modal")) {
      if (location.hash === "#" + d.id) history.replaceState(null, "", location.pathname + location.search);
      if (d._trigger) d._trigger.focus();
    }
  }, true);

  // Đếm ngược mã ghép 10 phút
  function initCountdowns(root) {
    root.querySelectorAll("[data-countdown]:not([data-started])").forEach(function (el) {
      el.setAttribute("data-started", "1");
      var left = parseInt(el.getAttribute("data-countdown"), 10);
      var timer = setInterval(function () {
        left -= 1;
        if (left <= 0) {
          clearInterval(timer);
          el.textContent = "Mã đã hết hạn — bấm “Tạo mã ghép” để lấy mã mới.";
          return;
        }
        var m = Math.floor(left / 60), s = left % 60;
        el.textContent = "Còn " + m + ":" + (s < 10 ? "0" : "") + s;
      }, 1000);
    });
  }

  document.addEventListener("click", function (e) {
    var plain = !e.ctrlKey && !e.metaKey && !e.shiftKey && e.button === 0;
    var tab = e.target.closest("[data-kid-tab]");
    if (tab && plain) {
      if (selectKid(tab.getAttribute("data-kid-tab"), false)) e.preventDefault();
      return;
    }
    var prof = e.target.closest("[data-profile]");
    if (prof && plain) {
      if (openProfile(prof.getAttribute("data-profile"), prof)) e.preventDefault();
      return;
    }
    var shut = e.target.closest("[data-dialog-close]");
    if (shut) {
      var dlg = shut.closest("dialog");
      if (dlg && dlg.open) { e.preventDefault(); dlg.close(); }
      return;
    }
    if (e.target.matches && e.target.matches("dialog.modal[open]")) { e.target.close(); return; }  // bấm ra nền mờ
    var cat = e.target.closest("[data-cat]");
    if (cat && plain) {
      var p = cat.getAttribute("data-cat").split(":");
      e.preventDefault();
      openCat(p[0], p[1], true);
      return;
    }
    var close = e.target.closest("[data-cat-close]");
    if (close && plain) {
      var q = close.getAttribute("data-cat-close").split(":");
      e.preventDefault();
      closeCats(q[0]);
      var back = document.querySelector('[data-cat="' + q[0] + ":" + q[1] + '"]');
      if (back) back.focus();
      return;
    }
    // Gợi ý lời nhắn dịu dàng: bấm chip để điền vào ô lời nhắn
    var chip = e.target.closest("[data-fill]");
    if (chip) {
      var box = document.getElementById(chip.getAttribute("data-fill"));
      if (box) { box.value = chip.textContent.trim(); box.focus(); }
    }
  });
  document.addEventListener("change", function (e) {
    if (e.target.matches("[data-autosubmit]")) e.target.form.submit();
  });

  // ---- mascot thương hiệu: nghiêng 2.5D theo con trỏ + nảy khi chạm (chỉ nghiêng ẢNH PHẲNG, không dựng 3D) ----
  // Dùng thuộc tính rotate/scale riêng (không phải transform) => cộng dồn với hoạt ảnh "float" đang chạy.
  function initTilt(root) {
    if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    root.querySelectorAll("img[data-tilt]:not([data-tilt-on])").forEach(function (img) {
      img.setAttribute("data-tilt-on", "");
      var area = img.closest(".hero-art") || img.parentElement, raf = 0, px = 0, py = 0;
      function apply() {
        raf = 0;
        var r = img.getBoundingClientRect();
        var nx = Math.max(-1, Math.min(1, (px - (r.left + r.width / 2)) / (r.width * 0.9)));
        var ny = Math.max(-1, Math.min(1, (py - (r.top + r.height / 2)) / (r.height * 0.9)));
        var rx = -ny * 10, ry = nx * 14, ang = Math.sqrt(rx * rx + ry * ry);
        img.style.rotate = ang < 0.3 ? "none" : rx.toFixed(2) + " " + ry.toFixed(2) + " 0 " + ang.toFixed(2) + "deg";
      }
      area.addEventListener("pointermove", function (e) {
        if (e.pointerType === "touch") return;
        px = e.clientX; py = e.clientY;
        if (!raf) raf = requestAnimationFrame(apply);
      });
      area.addEventListener("pointerleave", function () { img.style.rotate = "none"; });
      img.addEventListener("click", function () {
        img.classList.remove("pop"); void img.offsetWidth;   // chạm liên tiếp => chạy lại hoạt ảnh nảy
        img.classList.add("pop");
      });
      img.addEventListener("animationend", function (e) { if (e.animationName === "pop") img.classList.remove("pop"); });
    });
  }

  // ---- đếm số: "2h 05p", "38%", "12" chạy từ 0 lên; kết thúc luôn trả lại đúng chuỗi server đã in ----
  var NUMBERS = ".sb-num, .cc-num, .fact .num";
  function countUp(el, ms) {
    var node = el.firstChild;
    if (REDUCED || !node || node.nodeType !== 3) return;
    var end = el._end || node.nodeValue, m = /^\s*(?:(\d+)h(?:\s*(\d+)p)?|(\d+)(p|%)?)\s*$/.exec(end);
    if (!m) return;
    el._end = end;
    var time = m[1] !== undefined || m[4] === "p";
    var goal = m[1] !== undefined ? m[1] * 60 + (+m[2] || 0) : +m[3], t0 = performance.now(), run = el._run = (el._run || 0) + 1;
    if (!goal) return;
    (function step(now) {
      if (run !== el._run) return;
      var k = Math.min(1, Math.max(0, (now - t0) / ms)), v = Math.round(goal * (1 - Math.pow(1 - k, 4)));
      node.nodeValue = k === 1 ? end : time ? hm(v) : v + (m[4] || "");
      if (k < 1) requestAnimationFrame(step);
    })(t0);
  }

  // ---- cuộn tới đâu hiện tới đó. Chỉ ẩn phần còn nằm DƯỚI màn hình lúc tải, nên không nháy và không phụ thuộc JS để đọc được ----
  function initReveal() {
    document.querySelectorAll(".statbar .sb-num").forEach(function (n) { countUp(n, 1000); });
    if (REDUCED || !window.IntersectionObserver) return;
    var seen = new IntersectionObserver(function (entries) {
      entries.filter(function (en) { return en.isIntersecting; }).forEach(function (en, i) {
        var el = en.target, delay = Math.min(i, 7) * 60;   // nhiều thẻ cùng vào một lúc: lần lượt cách nhau 60 ms
        seen.unobserve(el);
        el.classList.remove("await-in");
        el.animate([{ opacity: 0, transform: "translateY(26px)" }, { opacity: 1, transform: "none" }], { duration: 640, delay: delay, easing: EASE, fill: "backwards" });
        el.querySelectorAll(NUMBERS).forEach(function (n) { countUp(n, 900 + delay); });
      });
    }, { rootMargin: "0px 0px -7% 0px" });
    document.querySelectorAll(".sec-head, .req-head, .req-card, .req-empty, .dev-slot, .donut-card, .cat-card, .chart-card, .fact, .form-grid > .panel, .pair-panel, " +
                              ".panel.danger, .step, .welcome-card, .faq-side, .faq, .help-strip, .cta .container > *").forEach(function (el) {
      if (el.getBoundingClientRect().top < window.innerHeight) return;   // đang thấy (hoặc thuộc hồ sơ con đang ẩn): để nguyên
      el.classList.add("await-in");
      seen.observe(el);
    });
  }

  // ---- thanh điều hướng: đổ bóng khi dính; mục lục trang của con: gạch chân trượt theo mục đang đọc ----
  function initNav() {
    var nav = document.querySelector(".nav"), util = document.querySelector(".util"), jump = document.querySelector(".jump");
    if (!window.IntersectionObserver || !nav) return;
    new IntersectionObserver(function (en) { nav.classList.toggle("stuck", !en[0].isIntersecting); }).observe(util);
    if (!jump) return;
    var box = jump.querySelector(".container"), links = Array.prototype.slice.call(box.querySelectorAll("a")), line = document.createElement("span");
    var parts = links.map(function (a) { return document.getElementById(a.getAttribute("href").slice(1)); }), inView = [], atEnd = false, cur = null, held = -1;
    line.className = "jump-line";
    box.appendChild(line);
    jump.classList.add("spy");
    function place() {
      line.style.transform = cur ? "translateX(" + cur.offsetLeft + "px) scaleX(" + cur.offsetWidth / 100 + ")" : "scaleX(0)";
    }
    function pick() {
      var i = -1;
      parts.forEach(function (p, k) { if (inView[k] && p.offsetWidth > window.innerWidth * .5) i = k; });   // mục lồng trong mục khác: lấy mục trong cùng
      if (atEnd) i = links.length - 1;
      if (held >= 0) i = held;   // vừa bấm một mục: giữ đúng mục đó tới khi người dùng tự cuộn (khối nửa hàng nằm cạnh khối khác)
      if (i < 0 && cur && window.scrollY > parts[0].offsetTop - window.innerHeight * .4) return;   // khoảng giữa hai mục: giữ mục vừa đọc
      var next = i < 0 ? null : links[i];
      if (next === cur) return;
      if (cur) cur.removeAttribute("aria-current");
      cur = next;
      if (cur) {
        cur.setAttribute("aria-current", "true");
        box.scrollTo({ left: cur.offsetLeft - (box.clientWidth - cur.offsetWidth) / 2, behavior: REDUCED ? "auto" : "smooth" });   // điện thoại: cuộn ngang tới mục
      }
      place();
    }
    var spy = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { inView[parts.indexOf(en.target)] = en.isIntersecting; });
      pick();
    }, { rootMargin: "-35% 0px -60% 0px" });
    parts.forEach(function (p) { if (p) spy.observe(p); });
    new IntersectionObserver(function (en) { atEnd = en[0].isIntersecting; pick(); }, { threshold: .6 }).observe(document.querySelector(".site-foot"));
    box.addEventListener("click", function (e) {
      var a = e.target.closest("a");
      if (a) { held = links.indexOf(a); pick(); }
    });
    ["wheel", "touchmove", "keydown", "pointerdown"].forEach(function (t) {
      window.addEventListener(t, function (e) { if (!(e.target.closest && e.target.closest(".jump"))) held = -1; }, { passive: true });
    });
    window.addEventListener("resize", place);
    if (document.fonts) document.fonts.ready.then(place);
  }

  // ---- phần tự cập nhật: VÁ tại chỗ thay vì thay cả thẻ ----
  function kids(n) { return Array.prototype.filter.call(n.childNodes, function (c) { return c.nodeType === 1 || (c.nodeType === 3 && c.nodeValue.trim()); }); }
  function htmxAttrs(n) {   // htmx chỉ đọc hx-post... MỘT lần khi gắn phần tử: nút đổi lệnh (Tạm dừng <-> Dùng tiếp) thì phải thay thật
    return Array.prototype.filter.call(n.attributes, function (t) { return /^hx-(?!swap-oob)/.test(t.name); }).map(function (t) { return t.name + "=" + t.value; }).sort().join("|");
  }
  function sameShape(a, b) {
    if (a.nodeType !== b.nodeType) return false;
    if (a.nodeType === 3) return true;
    var x = kids(a), y = kids(b);
    return a.tagName === b.tagName && htmxAttrs(a) === htmxAttrs(b) && x.length === y.length && x.every(function (c, i) { return sameShape(c, y[i]); });
  }
  function patch(a, b) {
    if (a.nodeType === 3) {
      if (a.nodeValue.trim() === b.nodeValue.trim()) return;
      a.nodeValue = b.nodeValue;
      if (!REDUCED) a.parentNode.animate([{ opacity: .2 }, { opacity: 1 }], { duration: 450, easing: "ease-out" });   // số vừa đổi: sáng dần lên
      return;
    }
    var busy = a.classList.contains("htmx-request");   // nút đang gửi lệnh: đừng xóa trạng thái chờ của htmx
    Array.prototype.forEach.call(b.attributes, function (t) {
      if (t.name !== "hx-swap-oob" && !(busy && t.name === "class") && a.getAttribute(t.name) !== t.value) a.setAttribute(t.name, t.value);
    });
    Array.prototype.slice.call(a.attributes).forEach(function (t) { if (!b.hasAttribute(t.name)) a.removeAttribute(t.name); });
    var y = kids(b);
    kids(a).forEach(function (c, i) { patch(c, y[i]); });
  }
  document.addEventListener("htmx:oobBeforeSwap", function (e) {
    var now = e.detail.target, next = e.detail.fragment.firstElementChild;
    if (!now || !next || !sameShape(now, next)) return;   // khác cấu trúc (vd ngoại tuyến -> đang dùng): để htmx thay cả thẻ
    e.detail.shouldSwap = false;
    patch(now, next);
  });
  document.addEventListener("htmx:oobAfterSwap", function (e) {
    if (!REDUCED && e.target.matches && e.target.matches(".device, .kst, .count")) e.target.animate([{ opacity: .3 }, { opacity: 1 }], { duration: 420, easing: "ease-out" });
  });

  // Khối "Yêu cầu của các con" hỏi server mỗi 5 giây: giống lần trước => không đụng vào; khác => chỉ thẻ MỚI trượt vào,
  // thẻ vừa trả lời trượt ra, phần bên dưới dịch êm theo chiều cao mới.
  var lastRequests = null, before = null;
  document.addEventListener("htmx:beforeSwap", function (e) {
    var d = e.detail;
    if (d.xhr.status === 400) { d.shouldSwap = true; d.isError = false; }
    if (!d.target || d.target.id !== "requests" || !d.shouldSwap) return;
    if (d.xhr.responseText === lastRequests) { d.shouldSwap = false; return; }
    lastRequests = d.xhr.responseText;
    before = { height: d.target.offsetHeight, ids: Array.prototype.map.call(d.target.querySelectorAll("[data-req]"), function (c) { return c.getAttribute("data-req"); }) };
    var button = d.requestConfig && d.requestConfig.elt, card = button && button.closest(".req-card");
    if (card && d.xhr.status === 200) card.classList.add("leaving", button.getAttribute("data-leave") === "ok" ? "ok" : "no");
  });
  function settleRequests(zone) {
    var was = before;
    before = null;
    zone.querySelectorAll("[data-req]").forEach(function (c) { if (was.ids.indexOf(c.getAttribute("data-req")) < 0) c.classList.add("is-new"); });
    var h = zone.offsetHeight;
    if (!REDUCED && Math.abs(h - was.height) > 2) {
      zone.animate([{ height: was.height + "px", overflow: "clip" }, { height: h + "px", overflow: "clip" }], { duration: 420, easing: EASE });
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    initTilt(document);
    initReveal();
    initNav();
    initCountdowns(document);
    initCharts(document, true);
    var m = /^#cd-(\d+)-([a-z]+)$/.exec(location.hash);   // mở sẵn nhóm khi tải trang với #cd-<con>-<nhóm>
    if (m) openCat(m[1], m[2], false);
    var hs = /^#hs-(\d+)$/.exec(location.hash);            // mở sẵn hồ sơ khi tải trang với #hs-<con>
    if (hs) openProfile(hs[1], null);
    if (/[?&]saved=/.test(location.search)) {              // đã hiện thông báo => bỏ ?saved khỏi URL (tải lại không hiện lại)
      try { history.replaceState(null, "", location.pathname + location.search.replace(/[?&]saved=[a-z]+/, "").replace(/^&/, "?") + location.hash); } catch (e) { /* bỏ qua */ }
    }
  });
  document.addEventListener("htmx:afterSwap", function (e) {
    if (before && e.detail.target && e.detail.target.id === "requests") settleRequests(e.detail.target);
    initCountdowns(e.target);
    initCharts(e.target, false);
  });
  // Lỗi mạng/HTTP: hiện thông báo thân thiện thay vì im lặng
  document.addEventListener("htmx:responseError", function (e) {
    var t = e.detail.target;
    if (t && e.detail.xhr.status !== 400) {
      if (t.id === "requests") lastRequests = null;   // lần hỏi sau phải vẽ lại khối này thay cho thông báo lỗi
      t.innerHTML = '<div class="toast warn">Chưa gửi được (mã ' + e.detail.xhr.status + '). Thử lại sau giây lát nhé.</div>';
    }
  });
})();
