/* AI·SW 마감보드 — 프론트엔드 스크립트 (빌드 도구 없이 동작) */
(function () {
  "use strict";

  var root = document.documentElement;
  var cardsWrap = document.getElementById("cards");
  if (!cardsWrap) return;

  var cards = Array.prototype.slice.call(cardsWrap.querySelectorAll(".card"));
  var qInput = document.getElementById("q");
  var chips = Array.prototype.slice.call(document.querySelectorAll("#catChips .chip"));
  var typeSelect = document.getElementById("typeFilter");
  var sortSelect = document.getElementById("sortBy");
  var countLabel = document.getElementById("countLabel");
  var empty = document.getElementById("empty");

  var state = { q: "", cat: "all", type: "all", sort: "deadline" };

  /* ------------------------------ 테마 --------------------------------- */
  var STORAGE_KEY = "curation-theme";
  try {
    var saved = localStorage.getItem(STORAGE_KEY);
    if (saved) root.setAttribute("data-theme", saved);
  } catch (e) { /* 사파리 프라이빗 모드 등 */ }

  var themeBtn = document.getElementById("themeToggle");
  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      var current = root.getAttribute("data-theme");
      var prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
      var isDark = current === "dark" || (current === "auto" && prefersDark);
      var next = isDark ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem(STORAGE_KEY, next); } catch (e) { /* noop */ }
    });
  }

  /* ---------------------------- 필터 적용 ------------------------------ */
  function normalize(text) {
    return (text || "").toLowerCase().replace(/\s+/g, " ").trim();
  }

  function apply() {
    var q = normalize(state.q);
    var visible = 0;

    cards.forEach(function (card) {
      var matchesQ = !q || normalize(card.dataset.title).indexOf(q) !== -1;
      var matchesCat = state.cat === "all" || card.dataset.category === state.cat;
      var matchesType = state.type === "all" || card.dataset.type === state.type;
      var show = matchesQ && matchesCat && matchesType;
      card.hidden = !show;
      if (show) visible += 1;
    });

    if (countLabel) countLabel.textContent = visible + "건";
    if (empty) empty.hidden = visible !== 0;
  }

  function sortCards() {
    var sorted = cards.slice().sort(function (a, b) {
      if (state.sort === "title") {
        return a.dataset.title.localeCompare(b.dataset.title, "ko");
      }
      var da = a.dataset.deadline || "9999-12-31";
      var db = b.dataset.deadline || "9999-12-31";
      return state.sort === "dday" ? db.localeCompare(da) : da.localeCompare(db);
    });
    sorted.forEach(function (card) { cardsWrap.appendChild(card); });
  }

  /* ------------------------------ 이벤트 -------------------------------- */
  var timer = null;
  if (qInput) {
    qInput.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(function () {
        state.q = qInput.value;
        apply();
      }, 120);
    });
    qInput.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        qInput.value = "";
        state.q = "";
        apply();
      }
    });
  }

  chips.forEach(function (chip) {
    chip.addEventListener("click", function () {
      chips.forEach(function (c) { c.classList.remove("is-active"); });
      chip.classList.add("is-active");
      state.cat = chip.dataset.cat;
      apply();
    });
  });

  if (typeSelect) {
    typeSelect.addEventListener("change", function () {
      state.type = typeSelect.value;
      apply();
    });
  }

  if (sortSelect) {
    sortSelect.addEventListener("change", function () {
      state.sort = sortSelect.value;
      sortCards();
    });
  }

  /* "/" 키로 검색창 포커스 */
  document.addEventListener("keydown", function (event) {
    var tag = (document.activeElement && document.activeElement.tagName) || "";
    if (event.key === "/" && tag !== "INPUT" && tag !== "SELECT" && tag !== "TEXTAREA") {
      event.preventDefault();
      if (qInput) qInput.focus();
    }
  });

  sortCards();
  apply();
})();
