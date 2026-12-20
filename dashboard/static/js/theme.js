/* Giao diện sáng / tối của dashboard phụ huynh.
   Tải KHÔNG defer trong <head>, trước tệp CSS: đặt <html data-theme="..."> trước khi trình duyệt vẽ => không nháy trắng.
   (CSP script-src 'self' cấm script nội tuyến nên phải là tệp riêng.)
   - Chưa chọn gì ("auto"): theo cài đặt sáng/tối của máy, đổi theo ngay khi máy đổi.
   - Đã chọn: lưu localStorage trên chính trình duyệt này (không gửi lên server), các tab đang mở đổi cùng lúc.
   - [data-theme-toggle] = nút mặt trời/mặt trăng; [data-theme-set="light|dark|auto"] = ba nút ở chân trang.
   Đổi xong phát sự kiện "themechange" trên document để app.js vẽ lại biểu đồ. */
(function () {
  "use strict";
  var KEY = "safeanchor-theme", root = document.documentElement;
  var sys = window.matchMedia("(prefers-color-scheme: dark)"), calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  var mode = load(), turn = 0;

  function load() {
    try { var v = localStorage.getItem(KEY); return v === "light" || v === "dark" ? v : "auto"; } catch (e) { return "auto"; }
  }
  function shown() { return mode === "auto" ? (sys.matches ? "dark" : "light") : mode; }

  function label() {   // chữ cho trình đọc màn hình + trạng thái ba nút ở chân trang
    var next = shown() === "dark" ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối";
    document.querySelectorAll("[data-theme-toggle]").forEach(function (b) { b.setAttribute("aria-label", next); b.title = next; });
    document.querySelectorAll("[data-theme-set]").forEach(function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-theme-set") === mode ? "true" : "false");
    });
  }
  function apply() {
    var now = shown();
    root.setAttribute("data-theme", now);
    var scheme = document.querySelector('meta[name="color-scheme"]'), bar = document.querySelector('meta[name="theme-color"]');
    if (scheme) scheme.content = now;
    if (bar) bar.content = now === "dark" ? "#070920" : "#000056";   // màu thanh trạng thái trên điện thoại
    label();
    document.dispatchEvent(new CustomEvent("themechange", { detail: now }));
  }

  // Đổi có chuyển động: vòng tròn màu mới lan ra từ nút vừa bấm
  function change(from) {
    if (root.getAttribute("data-theme") === shown()) { label(); return; }
    if (calm.matches || document.hidden) { apply(); return; }
    var mine = ++turn;
    if (!document.startViewTransition) {
      root.classList.add("theme-fade"); apply();
      setTimeout(function () { if (mine === turn) root.classList.remove("theme-fade"); }, 400);
      return;
    }
    var box = from ? from.getBoundingClientRect() : { left: innerWidth, top: 0, width: 0, height: 0 };
    var x = box.left + box.width / 2, y = box.top + box.height / 2;
    var r = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    root.setAttribute("data-theme-switch", "");
    var vt = document.startViewTransition(function () { root.classList.add("theme-now"); apply(); });   // theme-now: tắt transition lẻ để mọi thứ đổi màu cùng lúc
    vt.ready.then(function () {
      root.animate({ clipPath: ["circle(0px at " + x + "px " + y + "px)", "circle(" + r + "px at " + x + "px " + y + "px)"] },
                   { duration: 560, easing: "cubic-bezier(.45, 0, .15, 1)", fill: "both", pseudoElement: "::view-transition-new(root)" });
    }).catch(function () { /* bấm liên tiếp: lần đổi trước bị bỏ qua, màu vẫn đúng */ });
    vt.finished.catch(function () {}).then(function () { if (mine === turn) { root.removeAttribute("data-theme-switch"); root.classList.remove("theme-now"); } });
  }
  function choose(next, from) {
    mode = next;
    try { if (next === "auto") localStorage.removeItem(KEY); else localStorage.setItem(KEY, next); } catch (e) { /* chế độ riêng tư: chỉ nhớ trong trang này */ }
    change(from);
  }

  apply();
  document.addEventListener("DOMContentLoaded", label);
  document.addEventListener("click", function (e) {
    var t = e.target.closest && e.target.closest("[data-theme-toggle], [data-theme-set]");
    if (!t) return;
    choose(t.getAttribute("data-theme-set") || (shown() === "dark" ? "light" : "dark"), t);
  });
  sys.addEventListener("change", function () { if (mode === "auto") change(null); });
  window.addEventListener("storage", function (e) { if (e.key === KEY || e.key === null) { mode = load(); change(null); } });
  window.addEventListener("pageshow", function (e) { if (e.persisted) { mode = load(); if (root.getAttribute("data-theme") !== shown()) apply(); } });   // bấm Back
})();
