// Load some default stuff
$(function () {
  // Theme choice in the settings menu
  MarkThemeChoice();
  $(".themeChoice").on("click", function () {
    SetThemeChoice($(this).data("theme"));
  });
  // "Automatic" follows the computer's setting, also when it changes
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function () {
    if (GetThemeChoice() === "auto") ApplyTheme();
  });

  $("body").on("click", ".alert", function () {
    $(this).fadeOut();
  })

  // Add a show/hide toggle to every password field
  $("input[type=password]").each(function () {
    var input = $(this);
    var button = $(
      '<button type="button" class="btn btn-outline-secondary" title="Show password">' +
        '<i class="bi bi-eye"></i></button>'
    );
    input.wrap('<div class="input-group"></div>').after(button);
    button.on("click", function () {
      var show = input.attr("type") === "password";
      input.attr("type", show ? "text" : "password");
      button.attr("title", show ? "Hide password" : "Show password");
      button.find("i").toggleClass("bi-eye", !show).toggleClass("bi-eye-slash", show);
    });
  });
});

// -----------------------------------------------------------
// Some page wide utility functions
// -----------------------------------------------------------

// Check wether a certain element is contained within the array
function ArrayContainsItem(array, item) {
  for (var i = 0; i < array.length; i++) {
    if (array[i] === item) return true;
  }

  return false;
}

// The message of a failed request ({success: false, message} from the server),
// or `fallback` when there is none (e.g. the server could not be reached).
// Disables `button` until `request` (a jQuery ajax request) is done, so a double
// click doesn't send it twice. Returns the request.
function DisableUntilDone(button, request) {
  var element = $(button).prop("disabled", true);
  request.always(function () {
    element.prop("disabled", false);
  });
  return request;
}

function AjaxErrorMessage(jqXHR, fallback) {
  return (jqXHR && jqXHR.responseJSON && jqXHR.responseJSON.message) || fallback;
}

// Theme: the choice ("auto", "light" or "dark") is saved in the browser; "auto"
// follows the computer's setting. The page gets it before drawing (base.html).
function GetThemeChoice() {
  try {
    return localStorage.getItem("theme") || "auto";
  } catch (e) {
    return "auto";
  }
}

function SetThemeChoice(choice) {
  try {
    localStorage.setItem("theme", choice);
  } catch (e) {
    // Not saved (e.g. private browsing): applies to this page only
  }
  ApplyTheme(choice);
}

function IsDarkTheme() {
  return document.documentElement.getAttribute("data-bs-theme") === "dark";
}

// Applies the theme; the "themechange" event lets e.g. plots redraw in its colors
function ApplyTheme(choice) {
  choice = choice || GetThemeChoice();
  var dark =
    choice === "dark" ||
    (choice !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  var changed = dark !== IsDarkTheme();
  document.documentElement.setAttribute("data-bs-theme", dark ? "dark" : "light");
  MarkThemeChoice(choice);
  if (changed) $(document).trigger("themechange");
}

function MarkThemeChoice(choice) {
  choice = choice || GetThemeChoice();
  $(".themeChoice").each(function () {
    $(this).toggleClass("active", $(this).data("theme") === choice);
  });
}

// "To get access, contact an administrator: ..." (admins from window.adminContacts,
// set by the Manage pages)
function ContactAdminText() {
  var contacts = window.adminContacts || [];
  return (
    "To get access, contact an administrator" +
    (contacts.length ? ": " + contacts.join(", ") : "") +
    "."
  );
}


// Values remembered in this browser (localStorage, as JSON): not in cookies,
// which would be sent with every request although only the pages use them.
// Without storage (e.g. blocked in a private window), nothing is remembered.
function StoredValue(key, fallback) {
  try {
    var text = localStorage.getItem(key);
    return text === null ? fallback : JSON.parse(text);
  } catch (e) {
    return fallback;
  }
}

function StoreValue(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch (e) {
    // Not remembered
  }
}

// The last selection of the QA tool: [{datasetId, substance, variable}] in order
const SELECTION_STORAGE_KEY = "QAToolSelection";
// QuickStart: the last selection ("<datasetId>@<substance>") and the id of the
// dataset compared with
const QUICK_START_SELECTION_STORAGE_KEY = "QuickStartSelection";
const QUICK_START_REFERENCE_STORAGE_KEY = "QuickStartReferenceDataset";

// Older versions kept these in cookies: moved to the storage (unless already
// there) and the cookies deleted, so they are no longer sent
function MoveCookiesToStorage() {
  if (typeof Cookies === "undefined") return;
  var cookies = Cookies.get();
  var rows = {};
  Object.keys(cookies).forEach(function (name) {
    var match = /^Selected(Dataset|Substance|Variable)(\d+)$/.exec(name);
    if (!match) return;
    var row = (rows[match[2]] = rows[match[2]] || {});
    row[match[1].toLowerCase()] = cookies[name];
    Cookies.remove(name);
  });
  var selection = Object.keys(rows)
    .sort(function (a, b) {
      return a - b;
    })
    .map(function (index) {
      return rows[index];
    })
    .filter(function (row) {
      return row.dataset !== undefined;
    })
    .map(function (row) {
      return { datasetId: row.dataset, substance: row.substance, variable: row.variable };
    });
  if (selection.length > 0 && StoredValue(SELECTION_STORAGE_KEY) === undefined)
    StoreValue(SELECTION_STORAGE_KEY, selection);

  [
    ["QuickStartSelectedDataset", QUICK_START_SELECTION_STORAGE_KEY],
    ["SelectedReferenceStation", QUICK_START_REFERENCE_STORAGE_KEY],
  ].forEach(function (names) {
    var value = cookies[names[0]];
    if (value === undefined) return;
    if (StoredValue(names[1]) === undefined) StoreValue(names[1], value);
    Cookies.remove(names[0]);
  });
}
MoveCookiesToStorage();

firstSelect = true;
// Remembers the QA tool's selection (restored on the next visit)
function OnSelectedTimeSeriesChanged(timeSeriesSelectorInstance) {
  var selectedTimeSeries = timeSeriesSelectorInstance.GetSelectedTimeseries();
  if (firstSelect) {
    firstSelect = false;
    return;
  }
  // Don't overwrite the saved selection with rows whose substance didn't load
  var complete = selectedTimeSeries.every(function (timeSeries) {
    return timeSeries.DatasetId && timeSeries.Substance;
  });
  if (selectedTimeSeries.length > 0 && complete) {
    StoreValue(
      SELECTION_STORAGE_KEY,
      selectedTimeSeries.map(function (timeSeries) {
        return {
          datasetId: String(timeSeries.DatasetId),
          substance: timeSeries.Substance,
          variable: timeSeries.Variable,
        };
      })
    );
  }
}

// Generates a random guid
function Guid() {
  function s4() {
    return Math.floor((1 + Math.random()) * 0x10000)
      .toString(16)
      .substring(1);
  }
  return (
    s4() +
    s4() +
    "-" +
    s4() +
    "-" +
    s4() +
    "-" +
    s4() +
    "-" +
    s4() +
    s4() +
    s4()
  );
}

// Creates a new color by changing the lightness of an already existing color
function ColorLuminance(hex, lum) {
  // validate hex string
  hex = String(hex).replace(/[^0-9a-f]/gi, "");
  if (hex.length < 6) {
    hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
  }
  lum = lum || 0;

  // convert to decimal and change luminosity
  var rgb = "#",
    c,
    i;
  for (i = 0; i < 3; i++) {
    c = parseInt(hex.substr(i * 2, 2), 16);
    c = Math.round(Math.min(Math.max(0, c + c * lum), 255)).toString(16);
    rgb += ("00" + c).substr(c.length);
  }

  return rgb;
}

// Dates are shown in UTC, like the data: "2024-01-01" and "2024-01-01 00:56:59 UTC".
// value: a Date, or a date string of the server (ISO)
function FormatDate(value) {
  var date = new Date(value);
  return isNaN(date) ? String(value) : date.toISOString().slice(0, 10);
}

function FormatDateTime(value) {
  var date = new Date(value);
  if (isNaN(date)) return String(value);
  var iso = date.toISOString();
  return iso.slice(0, 10) + " " + iso.slice(11, 19) + " UTC";
}

// Gets a GET parameter from the url
function GetParameterByName(name) {
  name = name.replace(/[\[]/, "\\[").replace(/[\]]/, "\\]");
  var regex = new RegExp("[\\?&]" + name + "=([^&#]*)"),
    results = regex.exec(location.search);
  return results === null
    ? ""
    : decodeURIComponent(results[1].replace(/\+/g, " "));
}

function urlExists(url, callback) {
  var img = new Image();
  img.onload = function () {
    callback(true);
  };
  img.onerror = function () {
    callback(false);
  };
  img.src = url;
}

// The file name sent by the backend as `filename*=UTF-8''<encoded name>`
function GetFileNameFromHttpResponse(res) {
  var dispo = res.headers.get("Content-Disposition") || "";
  return decodeURIComponent(dispo.split("filename*=UTF-8''")[1] || "");
}
