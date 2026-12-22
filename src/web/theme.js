(() => {
  "use strict";
  const KEY = "dtw_theme", root = document.documentElement;
  const btns = document.querySelectorAll("[data-set-theme]");
  const read = () => { try { return localStorage.getItem(KEY) || "auto"; } catch { return "auto"; } };
  const apply = (v) => {
    if (v === "light" || v === "dark") root.dataset.theme = v; else delete root.dataset.theme;
    btns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.setTheme === v)));
  };
  btns.forEach((b) => b.addEventListener("click", () => {
    try { localStorage.setItem(KEY, b.dataset.setTheme); } catch { /* 無權限時只套用本次 */ }
    apply(b.dataset.setTheme);
    b.blur(); // 讓空白鍵等快捷鍵維持原行為
  }));
  apply(read());
})();
