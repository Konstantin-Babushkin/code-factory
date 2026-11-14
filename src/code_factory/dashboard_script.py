REFRESH_SECONDS = 30

TEMPLATE = """(function () {
  var VERSION = document.querySelector('meta[name="dashboard-version"]').content;
  var params = new URLSearchParams(location.search);
  var sort = parseInt(params.get("sort"), 10);
  var state = {
    isShowingAll: params.get("show") === "all",
    sortColumn: isNaN(sort) ? -1 : sort,
    isDescending: params.get("desc") === "1"
  };
  function save() {
    var next = new URLSearchParams();
    if (state.isShowingAll) { next.set("show", "all"); }
    if (state.sortColumn >= 0) { next.set("sort", String(state.sortColumn)); }
    if (state.sortColumn >= 0 && state.isDescending) { next.set("desc", "1"); }
    var query = next.toString();
    try { history.replaceState(null, "", location.pathname + (query ? "?" + query : "")); }
    catch (error) {}
  }
  function sortKey(row, column) {
    var cell = row.cells[column];
    if (!cell) { return ""; }
    return cell.hasAttribute("data-sort") ? cell.getAttribute("data-sort") : cell.textContent;
  }
  function compare(left, right) {
    var a = parseFloat(left), b = parseFloat(right);
    var isNumeric = !isNaN(a) && !isNaN(b) && String(a) === left && String(b) === right;
    if (isNumeric) { return a - b; }
    return left < right ? -1 : left > right ? 1 : 0;
  }
  function ageText(seconds) {
    if (seconds < 60) { return seconds + "s"; }
    if (seconds < 3600) { return Math.floor(seconds / 60) + "m"; }
    return Math.floor(seconds / 3600) + "h " + Math.floor((seconds % 3600) / 60) + "m";
  }
  function showAge() {
    var mark = document.getElementById("rendered");
    if (!mark) { return; }
    var age = Math.max(0, Math.floor(Date.now() / 1000) - Number(mark.getAttribute("data-at")));
    var isStale = age > Number(mark.getAttribute("data-stale-after"));
    mark.classList.toggle("stale", isStale);
    document.getElementById("age").textContent =
      isStale ? " - STALE, " + ageText(age) + " old" : " (" + ageText(age) + " ago)";
  }
  function apply() {
    var table = document.getElementById("tasks");
    if (!table) { return; }
    var body = table.tBodies[0];
    var rows = [].slice.call(body.querySelectorAll("tr.task"));
    if (state.sortColumn >= 0) {
      var sign = state.isDescending ? -1 : 1;
      rows.sort(function (x, y) {
        return sign * compare(sortKey(x, state.sortColumn), sortKey(y, state.sortColumn));
      });
      rows.forEach(function (row) { body.appendChild(row); });
    }
    rows.forEach(function (row) {
      row.hidden = !state.isShowingAll && row.hasAttribute("data-finished");
    });
    document.getElementById("hide-finished").checked = !state.isShowingAll;
    showAge();
  }
  function refresh() {
    fetch(location.href, { cache: "no-store" })
      .then(function (response) { return response.ok ? response.text() : Promise.reject(); })
      .then(function (text) {
        var page = new DOMParser().parseFromString(text, "text/html");
        var version = page.querySelector('meta[name="dashboard-version"]');
        if (version && version.content !== VERSION) {
          document.getElementById("reload").hidden = false;
        }
        var next = page.getElementById("view");
        var current = document.getElementById("view");
        if (next && next.innerHTML !== current.innerHTML) {
          current.replaceWith(next);
        }
        apply();
      })
      .catch(showAge);
  }
  document.getElementById("hide-finished").addEventListener("change", function (event) {
    state.isShowingAll = !event.target.checked;
    save();
    apply();
  });
  document.addEventListener("click", function (event) {
    var header = event.target.closest("#tasks th");
    if (!header) { return; }
    var column = header.cellIndex;
    state.isDescending = state.sortColumn === column ? !state.isDescending : false;
    state.sortColumn = column;
    save();
    apply();
  });
  apply();
  setInterval(refresh, __SECONDS__ * 1000);
})();
"""

SCRIPT = TEMPLATE.replace("__SECONDS__", str(REFRESH_SECONDS))
