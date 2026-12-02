// ------------------------------------------------------------------------------
// Holds all the javascript for the QATool page
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

var ctlFlagDataRange;
var ctlFlagData;
var ctlEditComment;
var timeSeriesSelectorInstance;
var ctlFlagsFilters;
var ctlSelectedPointsPanel;
var ctlFootprintPanel;

// Maximum number of points that can be selected at once for the point
// details / footprint panels below the plots to still show something.
const MAX_SELECTED_POINTS_TO_DISPLAY = 5;

// Runs as soon as the page is loaded and ready
$(function () {
  // Setup the controls
  ctlEditComment = new CtlEditComment("#hiddenContainer");
  ctlFlagData = new CtlFlagData(
    "#hiddenContainer",
    messageRenderingContainer,
    FlagsSet
  );
  ctlFlagDataRange = new CtlFlagDataRange(
    "#hiddenContainer",
    messageRenderingContainer,
    FlagsRangeSet
  );
  ctlFlagsFilters = new CtlFlagFilters("#flagsFilterContainer");
  ctlSelectedPointsPanel = new CtlSelectedPointsPanel("#SelectedPointsRows");
  ctlFootprintPanel = new CtlFootprintPanel("#SelectedPointsRows");

  // Before anything is drawn (a link from Quick start draws right away)
  RestoreSettings();
  $(RememberedSettings().join(", ")).on("change", SaveSettings);

  SetupAndPreselectDatasets();

  // Shortcuts: f toggles the footprint panel, h the tooltips, p the point
  // details panel. Not while typing (a letter in a select picks an option) or
  // with a modifier key (browser shortcuts).
  var shortcuts = { f: "#CbxShowFootprint", h: "#CbxHideTooltips", p: "#CbxShowPointDetails" };
  $(document).on("keypress", function (e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if ($(e.target).is("input, textarea, select, [contenteditable]")) return;
    var checkbox = shortcuts[e.key];
    if (checkbox) $(checkbox).click();
  });

  $('#CbxHideTooltips').change(function() {
      setTooltipsVisibility();
    });

  // Once data is loaded: ticking a plot draws (or removes) only that plot; the
  // display options and the flag filter redraw all of them
  Plots.forEach(function (plot) {
    $(plot.checkbox).change(function () {
      if (loadedPlots !== undefined) DrawPlots([plot]);
    });
  });
  // The plots keep their zoom when drawn again (see CtlPlot.CreateChart), except
  // for the overlay of years: the time axis changes meaning (one year for all).
  // Bound first: runs before the redraw below.
  $("#CbxSplitByYear").change(function () {
    Plots.forEach(function (plot) {
      plot.control.DiscardZoom();
    });
  });
  $(
    "#CbxRenderOnSeparateYAxis, #CbxSplitByYear, #CbxInvertRenderingOrder, #FlagFilterSelect"
  ).change(function () {
    if (loadedPlots !== undefined) DrawPlots();
  });

  $("#CbxShowPointDetails").change(function () {
    $(".selectedPointDetailsCol").toggle($(this).is(":checked"));
  });
  $("#CbxShowFootprint").change(function () {
    $(".selectedFootprintCol").toggle($(this).is(":checked"));
  });
});

// The settings remembered between visits (in this browser): the plots ticked, the
// plot options, the selected points options and the flag filter (selectors)
function RememberedSettings() {
  return Plots.map(function (plot) {
    return plot.checkbox;
  }).concat([
    "#CbxRenderOnSeparateYAxis",
    "#CbxInvertRenderingOrder",
    "#CbxHideTooltips",
    "#CbxSplitByYear",
    "#CbxShowFootprint",
    "#CbxShowPointDetails",
    "#FlagFilterSelect",
  ]);
}

const SETTINGS_STORAGE_KEY = "QAToolSettings";

function SaveSettings() {
  var settings = {};
  RememberedSettings().forEach(function (selector) {
    var input = $(selector);
    settings[selector] = input.is("select") ? input.val() : input.prop("checked");
  });
  StoreValue(SETTINGS_STORAGE_KEY, settings);
}

// Sets the inputs to the settings saved by SaveSettings; settings saved by an
// older version, or a flag filter that no longer exists, are skipped
function RestoreSettings() {
  var settings = StoredValue(SETTINGS_STORAGE_KEY, {});
  if (!settings || typeof settings !== "object") return;
  RememberedSettings().forEach(function (selector) {
    if (!(selector in settings)) return;
    var input = $(selector);
    if (!input.is("select")) input.prop("checked", !!settings[selector]);
    else if (input.find("option").filter(function () {
      return this.value === settings[selector];
    }).length)
      input.val(settings[selector]);
  });
}

// Some constants / default values and global variable
var messageRenderingContainer = "#MessageContainer";
var defaultMessageTimeout = 10;
// The plots, in the order of the page. To add a plot: an entry here, and its
// checkbox (Plots box) and container (#plots) in qa_tool.html.
//   checkbox: shows the plot when ticked
//   control: the plot control (see CtlPlot), drawing into its container
//   draw(control, view): draws the loaded data; view: see DrawPlots
//   problem(selectedTimeseries): optional, why the plot can't be drawn for these
//     time series: its checkbox is then disabled, with the reason on hover
//   showsPoints: the points can be selected and flagged in this plot
//   showsSelection: the selected points are shown in this plot (display only)
var Plots = [
  {
    checkbox: "#CbxRenderAsScatter",
    control: new CtlScatterPlot("plotContainerScatterer", OnPointSelect, EditComment),
    showsPoints: true,
    problem: ScatterPlotProblem,
    draw: function (control, view) {
      var axes = PlottingUtils.SetupAxisForScatterPlot(view.selectedTimeseries);
      control.SetData(
        PlottingUtils.SetupTimeSeries(view.plotData, view.selectedTimeseries, {
          scatterPlot: true,
          yAxes: axes.y,
          xAxes: axes.x,
          isReversed: view.isReversed,
          flagsToShow: view.flagsToShow,
          ignoredFlags: view.ignoredFlags,
        })
      );
      control.Render(axes);
    },
  },
  {
    checkbox: "#CbxRenderPrecisionAndAccuracy",
    control: new CtlStackPlot(
      "plotContainerStackPrecisionAndAccuracy",
      OnPointSelect,
      EditComment
    ),
    draw: function (control, view) {
      control.SetData(
        PlottingUtils.SetupPrecisionAndAccuracy(
          view.plotData,
          view.selectedTimeseries,
          view.flagsToShow
        )
      );
      control.Render();
    },
  },
  {
    checkbox: "#CbxRenderAsStack",
    control: new CtlStackPlot("plotContainerStack", OnPointSelect, EditComment),
    showsPoints: true,
    draw: function (control, view) {
      var yAxes = PlottingUtils.SetupYAxis(view.selectedTimeseries, view.separateYAxes);
      control.SetData(
        PlottingUtils.SetupTimeSeries(view.plotData, view.selectedTimeseries, {
          yAxes: yAxes,
          isReversed: view.isReversed,
          flagsToShow: view.flagsToShow,
          ignoredFlags: view.ignoredFlags,
          splitByYear: view.splitByYear,
        })
      );
      control.Render(yAxes);
    },
  },
  {
    checkbox: "#CbxRenderDistribution",
    control: new CtlDistributionPlot("plotContainerDistribution"),
    showsSelection: true,
    draw: function (control, view) {
      control.SetData({
        plotData: view.plotData,
        selectedTimeSeries: view.selectedTimeseries,
        yAxes: PlottingUtils.SetupYAxis(view.selectedTimeseries, view.separateYAxes),
        flagsToShow: view.flagsToShow,
        perYear: view.splitByYear,
      });
      control.Render();
    },
  },
];
// The plots in which points can be selected and flagged
var PointPlots = Plots.filter(function (plot) {
  return plot.showsPoints;
});
// The plots showing the selected points
var SelectionPlots = Plots.filter(function (plot) {
  return plot.showsPoints || plot.showsSelection;
});
// Number of the latest DrawPlots; each plot remembers the draw it waits for
// (plot.drawNumber), so an older draw leaves the plots a newer one took over
var drawNumber = 0;
var selectedPoints = [];
// The loaded points: one { DatasetId, Substance, Variable, Data } per time series
var plotData = [];
// Number of the latest RenderPlots, so the replies of older ones are ignored
var renderNumber = 0;
// What the data was last loaded for ({ selectedTimeseries }),
// so display options can redraw them without loading the data again
var loadedPlots = undefined;
// Whether the latest "Load data" failed (nothing drawn): the button stays highlighted
var loadFailed = false;

// The time series to preselect, as CtlTimeseriesSelect preselection objects:
// from the address (preselectDatasets=<datasetId>@<substance>;... and optionally
// preselectVariables=<variable>;... in the same order), else the last selection
// (remembered in the browser, see OnSelectedTimeSeriesChanged). A ReferenceDataSet
// in the address adds a row of that dataset for each substance and variable.
function GetTimeseriesToPreselect() {
  var preselections = [];
  var fromAddress = GetParameterByName("preselectDatasets");
  if (fromAddress !== "") {
    var variables = GetParameterByName("preselectVariables").split(";");
    fromAddress.split(";").forEach(function (text, i) {
      if (text !== "")
        preselections.push(
          CtlTimeseriesSelect.ParsePreselection(text, variables[i])
        );
    });
  } else {
    var saved = StoredValue(SELECTION_STORAGE_KEY, []);
    (Array.isArray(saved) ? saved : []).forEach(function (row) {
      if (!row || !row.datasetId) return;
      preselections.push({
        datasetId: String(row.datasetId),
        substance: row.substance || undefined,
        variable: row.variable || undefined,
        isReference: false,
      });
    });
  }

  var referenceDataset = GetParameterByName("ReferenceDataSet");
  if (referenceDataset !== "") {
    var added = [];
    preselections.slice().forEach(function (preselection) {
      var key = preselection.substance + "|" + preselection.variable;
      if (added.indexOf(key) > -1) return;
      added.push(key);
      preselections.push({
        datasetId: referenceDataset,
        substance: preselection.substance,
        variable: preselection.variable,
        isReference: true,
      });
    });
  }
  return preselections;
}

function SetupAndPreselectDatasets() {
  var preselections = GetTimeseriesToPreselect();
  // Opened from a link (QuickStart): load and plot right away. Otherwise (the last
  // selection, from the cookies) wait for "Load data" before downloading data.
  var renderWhenReady = GetParameterByName("preselectDatasets") !== "";
  var numberOfTimeSeriesPreselected = 0;
  timeSeriesSelectorInstance = new CtlTimeseriesSelect(
    "#TimeseriesTable",
    function () {
      OnSelectedTimeSeriesChanged(timeSeriesSelectorInstance);
      ShowWhetherLoadIsNeeded();
      ShowPlotsAvailability();
    },
    preselections,
    // Render once every preselected row is ready
    renderWhenReady
      ? function () {
          numberOfTimeSeriesPreselected++;
          if (numberOfTimeSeriesPreselected == preselections.length)
            RenderPlotsWrapper();
        }
      : undefined,
    // Variable column
    true,
    // Rows can be removed and moved
    true
  );
}

// This wrapper enables to call RenderPlots() (a very compuation heavy method)
// to be called without blocking the user interaction with the browser.
// It does this by using "setTimeout" which spawns a new thread running the task
function RenderPlotsWrapper() {
  // First step is to gather all the data from all the selected tiemseries
  CtlLoading.GetInstance().Show();

  // Call the RenderPlots() function in a new thread
  setTimeout(
    (function () {
      return function () {
        RenderPlots();
      };
    })(),
    20
  );
}

// Gets called when the user hits "Load data"
// Renders the plots
function RenderPlots() {
  // A newer render (e.g. a second click) replaces this one
  var thisRender = ++renderNumber;
  loadFailed = false;

  // First, destroy all existing plots
  DestroyPlots();

  // Get the selected timeseries
  var selectedTimeseries = timeSeriesSelectorInstance.GetSelectedTimeseries();
  if (!AnyPlotTicked()) {
    new CtlMessageRenderer(
      messageRenderingContainer,
      "warning",
      "Nothing to show: choose at least one plot.",
      defaultMessageTimeout
    );
    CtlLoading.GetInstance().Hide();
    return;
  }

  // Load the data of every selected time series, once per dataset, substance
  // and variable
  var loaded = [];
  var requests = {};
  selectedTimeseries.forEach(function (timeseries) {
    var key = [timeseries.DatasetId, timeseries.Substance, timeseries.Variable].join("|");
    if (key in requests) return;
    requests[key] = LoadPlotData(
      loaded,
      timeseries.DatasetId,
      timeseries.Substance,
      timeseries.Variable
    );
  });

  $.when
    .apply($, Object.values(requests))
    .done(function () {
      if (thisRender !== renderNumber) return;
      plotData = loaded;
      loadedPlots = { selectedTimeseries: selectedTimeseries };
      ShowWhetherLoadIsNeeded();
      DrawPlots();
    })
    .fail(function () {
      // Nothing is drawn (the error is shown): "Load data" stays highlighted
      if (thisRender !== renderNumber) return;
      loadFailed = true;
      ShowWhetherLoadIsNeeded();
    })
    .always(function () {
      CtlLoading.GetInstance().Hide();
    });
}

// Highlights "Load data" when the selected time series are not the ones plotted
// (with a note), or when the last load failed
function ShowWhetherLoadIsNeeded() {
  var key = function (timeseries) {
    return timeseries
      .map(function (t) {
        return [t.DatasetId, t.Substance, t.Variable].join("|");
      })
      .join(";");
  };
  var needed =
    loadedPlots !== undefined &&
    key(timeSeriesSelectorInstance.GetSelectedTimeseries()) !==
      key(loadedPlots.selectedTimeseries);
  $(".renderPlotsButton")
    .toggleClass("btn-primary", !(needed || loadFailed))
    .toggleClass("btn-warning", needed || loadFailed);
  $("#LoadDataNote").toggle(needed);
}

// Ticked, and available for the selected time series (to load them)
function IsPlotShown(plot) {
  return $(plot.checkbox).is(":checked:enabled");
}

function AnyPlotTicked() {
  return Plots.some(IsPlotShown);
}

// Disables the checkbox of the plots that can't be drawn for the selected time
// series; hovering it tells why
function ShowPlotsAvailability() {
  var selectedTimeseries = timeSeriesSelectorInstance.GetSelectedTimeseries();
  Plots.forEach(function (plot) {
    var problem = plot.problem && plot.problem(selectedTimeseries);
    var row = $(plot.checkbox).prop("disabled", !!problem).closest(".form-check");
    if (row.data("title") === undefined) row.data("title", row.attr("title") || "");
    row.attr("title", problem ? "Unavailable: " + problem : row.data("title"));
  });
}

// The scatter plot pairs the time series (1 vs 2, 3 vs 4...) of a same dataset
function ScatterPlotProblem(selectedTimeseries) {
  if (selectedTimeseries.length % 2 !== 0)
    return "it needs pairs of time series (an even number of rows).";
  for (var i = 0; i < selectedTimeseries.length; i += 2)
    if (selectedTimeseries[i].DatasetId !== selectedTimeseries[i + 1].DatasetId)
      return "both time series of a pair (rows 1 and 2, 3 and 4...) must be of the same dataset.";
}

// Runs callback once the browser has shown the page as it is now (e.g. the
// loading marks), instead of blocking it until all the plots are drawn
function AfterPaint(callback) {
  requestAnimationFrame(function () {
    setTimeout(callback, 0);
  });
}

// Draws the loaded data (loadedPlots, plotData) in the ticked plots among
// `plots` (default: all), with the current display options and flag filter,
// keeping the selected points. Plots not ticked are removed. The plots are drawn
// one after the other, each with a loading mark until it is drawn.
function DrawPlots(plots = Plots) {
  var thisDraw = ++drawNumber;
  var view = {
    plotData: plotData,
    selectedTimeseries: loadedPlots.selectedTimeseries,
    flagsToShow: ctlFlagsFilters.getFlagsToShow(),
    ignoredFlags: ctlFlagsFilters.getMarkerIgnoredFlags(),
    separateYAxes: $("#CbxRenderOnSeparateYAxis").is(":checked"),
    splitByYear: $("#CbxSplitByYear").is(":checked"),
    isReversed: $("#CbxInvertRenderingOrder").is(":checked"),
  };

  var toDraw = plots.filter(function (plot) {
    // Available for the loaded time series, not the selected ones (IsPlotShown):
    // a row added but not loaded yet must not remove the plot of the loaded data
    var draw =
      $(plot.checkbox).is(":checked") &&
      !(plot.problem && plot.problem(view.selectedTimeseries));
    plot.drawNumber = draw ? thisDraw : undefined;
    if (!draw) plot.control.Destroy();
    SetPlotLoading(plot, draw);
    return draw;
  });

  var drawNext = function () {
    // Plots a newer draw took over are left to it
    toDraw = toDraw.filter(function (plot) {
      return plot.drawNumber === thisDraw;
    });
    if (toDraw.length === 0) return;
    var plot = toDraw.shift();
    plot.drawNumber = undefined;
    try {
      plot.draw(plot.control, view);
      plot.control.SetTooltipsEnabled(!$("#CbxHideTooltips").is(":checked"));
      if (SelectionPlots.indexOf(plot) > -1) plot.control.SetSelectedPoints(selectedPoints);
    } finally {
      SetPlotLoading(plot, false);
      AfterPaint(drawNext);
    }
  };
  AfterPaint(drawNext);
}

function SetPlotLoading(plot, loading) {
  $("#" + plot.control.Container).toggleClass("plotLoading", loading);
}

// Requests the points of a substance's variable (a promise of the points)
function FetchTimeSeries(datasetId, substance, variable) {
  return $.ajax({
    url: "/QATool/GetTimeSeriesData",
    data: { dataset_id: datasetId, substance: substance, variable: variable },
    type: "GET",
    dataType: "json",
  });
}

// Loads the points of a substance's variable into `loaded` (see plotData). The
// returned promise fails if the request fails (after showing the error).
function LoadPlotData(loaded, datasetId, substance, variable) {
  return FetchTimeSeries(datasetId, substance, variable).then(
    function (points) {
      loaded.push({
        DatasetId: datasetId,
        Substance: substance,
        Variable: variable,
        Data: points,
      });
    },
    function (jqXHR) {
      new CtlMessageRenderer(
        messageRenderingContainer,
        "error",
        AjaxErrorMessage(jqXHR, "Could not load the data of the plot")
      );
      // Still failed: returning nothing would make the load look successful
      return $.Deferred().reject(jqXHR);
    }
  );
}

// When a point gets selected
function OnPointSelect(event) {
  var source = "stack";

  // Without Ctrl, Cmd (macOS) or Shift held down, the click replaces the selection
  if (!event.ctrlKey && !event.metaKey && !event.shiftKey) selectedPoints = [];

  // If the id contains a ";" it means the point was selected on the scatter plot
  // in that case we will have to select 2 points on the stack plot (or one, when
  // two variables of the same substance are plotted against each other)
  if (this.id.indexOf(";") > -1) {
    this.id.split(";").forEach(function (pointId, index, pointIds) {
      if (pointIds.indexOf(pointId) === index) TooglePointSelection(pointId);
    });
    source = "scatter";
  } else {
    TooglePointSelection(this.id);
  }

  MarkSelectedPoints(source);

  return true;
}

// Toggles a selected point in the global list of selected points
function TooglePointSelection(pointId) {
  var index = selectedPoints.indexOf(pointId);
  if (index > -1) selectedPoints.splice(index, 1);
  else selectedPoints.push(pointId);
}

// Updates the selected points on the graphs
function MarkSelectedPoints(source) {
  // Mark the points on the plots (plots that aren't drawn ignore it)
  SelectionPlots.forEach(function (plot) {
    plot.control.SetSelectedPoints(selectedPoints);
  });

  BuildSelectedPointRows(selectedPoints);
  ctlSelectedPointsPanel.Refresh(
    selectedPoints,
    plotData,
    timeSeriesSelectorInstance.GetSelectedTimeseries()
  );
  ctlFootprintPanel.Refresh(selectedPoints);
}

// Builds, for each selected point, a row with a details slot and a footprint
// slot side by side, that CtlSelectedPointsPanel and CtlFootprintPanel then
// render their content into (see their Refresh methods).
function BuildSelectedPointRows(selectedPoints) {
  var rowsContainer = $("#SelectedPointsRows");
  rowsContainer.empty();

  if (!selectedPoints || selectedPoints.length === 0) {
    rowsContainer.html(
      '<div class="selectedPointEmpty">Select a point to see details</div>'
    );
    return;
  }

  if (selectedPoints.length > MAX_SELECTED_POINTS_TO_DISPLAY) {
    rowsContainer.html(
      '<div class="selectedPointEmpty">Too many points selected to show details: select at most ' +
        MAX_SELECTED_POINTS_TO_DISPLAY +
        ".</div>"
    );
    return;
  }

  var showDetails = $("#CbxShowPointDetails").is(":checked");
  var showFootprint = $("#CbxShowFootprint").is(":checked");

  // Point ids contain substance names, so they are set with .attr() rather
  // than concatenated into HTML
  selectedPoints.forEach(function (pointId) {
    rowsContainer.append(
      $('<div class="selectedPointRow">').append(
        $('<div class="selectedPointDetailsCol">')
          .attr("id", "PointDetailsSlot_" + pointId)
          .css("display", showDetails ? "block" : "none"),
        $('<div class="selectedFootprintCol">')
          .attr("id", "FootprintSlot_" + pointId)
          .css("display", showFootprint ? "block" : "none")
      )
    );
  });
}

// Opens the edit comment dialog
function EditComment(src) {
  // The time series plotted, not the current selection (which may have changed)
  ctlEditComment.OpenDialog(src.point, plotData, loadedPlots.selectedTimeseries);
}

// Opens the dialog to flag selected points
function OpenFlagPointsDialog() {
  if (selectedPoints === undefined || selectedPoints.length === 0) {
    new CtlMessageRenderer(
      messageRenderingContainer,
      "warning",
      "No points selected: select points in the plots first."
    );
    return;
  }

  ctlFlagData.Show(selectedPoints);
}

// Gets called when the dialog to flag points was completed: the plots and the
// selected points panel are redrawn from the refetched data (the selection is
// kept). With allSubstances, every substance of the points' datasets changed.
function FlagsSet(allSubstances) {
  RefreshPointsData(selectedPoints, allSubstances);
}

// A data point of a substance, as identified by the backend (PointId in
// backend/dataset_storage.py): "yyyymmddHHMMSS_substance_datasetId". The ids
// come from the backend; String(pointId) gives the same text back.
class PointId {
  constructor(time, substance, datasetId) {
    this.time = time; // yyyymmddHHMMSS, UTC
    this.substance = substance;
    this.datasetId = datasetId;
  }

  // The parts of a point id, or undefined if it isn't one
  static Parse(text) {
    var parts = text.split("_");
    if (parts.length !== 3 || !/^\d{14}$/.test(parts[0]) || !/^\d+$/.test(parts[2]))
      return undefined;
    return new PointId(parts[0], parts[1], Number(parts[2]));
  }

  toString() {
    return this.time + "_" + this.substance + "_" + this.datasetId;
  }
}

// Refetches the loaded data of the substances the given points belong to (all
// their variables; all substances of their datasets with allSubstances), then
// redraws (see RefreshLoadedData)
function RefreshPointsData(pointIds, allSubstances = false) {
  var points = (pointIds || []).map(PointId.Parse).filter(Boolean);
  RefreshLoadedData(function (entry) {
    return points.some(function (point) {
      return (
        entry.DatasetId == point.datasetId &&
        (allSubstances || entry.Substance === point.substance)
      );
    });
  });
}

// Refetches the entries of plotData for which isAffected(entry) is true, updates
// them in place, then redraws the plots and the selected points panel, so they
// show the flags and comments just changed. Of overlapping refreshes of an
// entry, the last one requested wins.
function RefreshLoadedData(isAffected) {
  var refreshedData = plotData;
  var failure;
  var requests = plotData.filter(isAffected).map(function (entry) {
    var thisRefresh = (entry.refreshNumber = (entry.refreshNumber || 0) + 1);
    return FetchTimeSeries(entry.DatasetId, entry.Substance, entry.Variable).then(
      function (points) {
        if (entry.refreshNumber === thisRefresh) entry.Data = points;
      },
      function (jqXHR) {
        failure = jqXHR;
        // The other requests still count
        return $.Deferred().resolve();
      }
    );
  });
  if (requests.length === 0) return;

  $.when.apply($, requests).always(function () {
    // Other data was loaded, or the plots were cleared, in the meantime
    if (plotData !== refreshedData || loadedPlots === undefined) return;
    if (failure)
      new CtlMessageRenderer(
        messageRenderingContainer,
        "warning",
        "Saved, but the plots could not be updated (" +
          AjaxErrorMessage(failure, "request failed") +
          "): reload the data to see the change"
      );
    DrawPlots();
    ctlSelectedPointsPanel.Refresh(
      selectedPoints,
      plotData,
      timeSeriesSelectorInstance.GetSelectedTimeseries()
    );
  });
}

// Will destroy all the rendered plots
function DestroyPlots() {
  Plots.forEach(function (plot) {
    // Stops a draw still running
    plot.drawNumber = undefined;
    plot.control.Destroy();
    SetPlotLoading(plot, false);
  });

  loadedPlots = undefined;
  ShowWhetherLoadIsNeeded();
  selectedPoints = [];
  BuildSelectedPointRows([]);
  ctlSelectedPointsPanel.Refresh([], [], []);
  ctlFootprintPanel.Refresh([]);
}

function OpenFlagDateRange() {
  ctlFlagDataRange.Show(
    loadedPlots ? loadedPlots.selectedTimeseries : [],
    ShownTimeRange
  );
}

// The time range shown in the plots ({ min, max } in milliseconds, UTC), or
// undefined: that of the stack plot, else of the precision and accuracy plot.
// Not of the stack plot with "Same year overlay": its x axis is one year for all.
function ShownTimeRange() {
  var checkboxes = $("#CbxSplitByYear").is(":checked")
    ? ["#CbxRenderPrecisionAndAccuracy"]
    : ["#CbxRenderAsStack", "#CbxRenderPrecisionAndAccuracy"];
  for (var i = 0; i < checkboxes.length; i++) {
    var plot = Plots.find(function (plot) {
      return plot.checkbox === checkboxes[i];
    });
    var range = plot.control.GetShownXRange();
    if (range !== undefined) return range;
  }
  return undefined;
}

// Gets called when a date range was flagged, on a substance of a dataset (all
// its substances if substance is null)
function FlagsRangeSet(datasetId, substance) {
  RefreshLoadedData(function (entry) {
    return entry.DatasetId == datasetId && (substance === null || entry.Substance === substance);
  });
}

function setTooltipsVisibility() {
  var enabled = !$("#CbxHideTooltips")[0].checked;
  Plots.forEach(function (plot) {
    plot.control.SetTooltipsEnabled(enabled);
  });
}
