REFRESH_SECONDS = 30
STORAGE_KEY = "code-factory-dashboard"

TEMPLATE = """(function () {
  var KEY = "__KEY__";
  var state = { hideFinished: false, sortColumn: -1, isDescending: false };
  try {
    var saved = JSON.parse(localStorage.getItem(KEY) || "{}");
    state.hideFinished = saved.hideFinished === true;
    state.sortColumn = typeof saved.sortColumn === "number" ? saved.sortColumn : -1;
    state.isDescending = saved.isDescending === true;
  } catch (error) {}
  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (error) {}
  }
  function sortKey(row, column) {
    var cell = row.cells[column];
    return cell.hasAttribute("data-sort") ? cell.getAttribute("data-sort") : cell.textContent;
  }
  function compare(left, right) {
    var a = parseFloat(left), b = parseFloat(right);
    var isNumeric = !isNaN(a) && !isNaN(b) && String(a) === left && String(b) === right;
    if (isNumeric) { return a - b; }
    return left < right ? -1 : left > right ? 1 : 0;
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
      row.hidden = state.hideFinished && row.hasAttribute("data-finished");
    });
    document.getElementById("hide-finished").checked = state.hideFinished;
  }
  function refresh() {
    fetch(location.href, { cache: "no-store" })
      .then(function (response) { return response.ok ? response.text() : Promise.reject(); })
      .then(function (text) {
        var next = new DOMParser().parseFromString(text, "text/html").getElementById("view");
        var current = document.getElementById("view");
        if (next && next.innerHTML !== current.innerHTML) {
          current.replaceWith(next);
          apply();
        }
      })
      .catch(function () {});
  }
  document.getElementById("hide-finished").addEventListener("change", function (event) {
    state.hideFinished = event.target.checked;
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

SCRIPT = TEMPLATE.replace("__KEY__", STORAGE_KEY).replace("__SECONDS__", str(REFRESH_SECONDS))
