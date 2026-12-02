// ------------------------------------------------------------------------------
// This control renders the distribution of the values of each time series, as
// violins or box plots (chartjs-chart-boxplot), optionally split in periods
// ------------------------------------------------------------------------------

const DISTRIBUTION_STYLES = [
  { type: "violin", text: "Violin" },
  { type: "boxplot", text: "Box plot" },
];

// Splits chosen in the toolbar (per year comes from "Same year overlay")
const DISTRIBUTION_SPLITS = [
  { mode: "none", text: "No split" },
  { mode: "latest", text: "Latest year vs earlier" },
  { mode: "date", text: "At date..." },
];

class CtlDistributionPlot extends CtlPlot {
  // Kept between renders, so the choices stay when plotting other data
  Style = DISTRIBUTION_STYLES[0].type;
  SplitMode = DISTRIBUTION_SPLITS[0].mode;
  // "yyyy-mm-dd" of the "At date" split; 1 January of the latest year by default
  SplitDate = undefined;
  // Point ids of the selected points, shown over the distributions (display only:
  // points are selected in the other plots)
  SelectedPoints = [];

  constructor(container) {
    super(container);
  }

  // Data (SetData): what the distributions are computed from, so a change of
  // split doesn't need the data again:
  // { plotData, selectedTimeSeries, yAxes, flagsToShow, perYear }
  // (see PlottingUtils.SetupDistributions)
  Render() {
    var source = this.Data;
    this.Distributions = PlottingUtils.SetupDistributions(
      source.plotData,
      source.selectedTimeSeries,
      source.yAxes,
      source.flagsToShow,
      this.GetSplit()
    );

    this.CreateChart({
      type: this.Style,
      scales: this.Distributions.scales,
      interactionAxis: "x",
      // The categories name the time series; datasets only group the y scales
      legend: false,
      toolbarButtons: this.StyleButtons().concat(this.SplitControls()),
    });
  }

  BuildChartData() {
    return {
      labels: this.Distributions.labels,
      datasets: this.Distributions.datasets.concat(this.SelectedPointsDatasets()),
    };
  }

  // The selected points, at their value in their time series' distribution
  SelectedPointsDatasets() {
    return PlottingUtils.DistributionMarkers(this.Distributions, this.SelectedPoints, {
      pointStyle: "circle",
      pointRadius: SELECTED_POINT_STYLE.radius - 2,
      pointHoverRadius: SELECTED_POINT_STYLE.radius,
      pointBackgroundColor: SELECTED_POINT_STYLE.backgroundColor,
      pointBorderColor: SELECTED_POINT_STYLE.borderColor,
    });
  }

  // Redraws only if the selection changed (e.g. not right after drawing)
  SetSelectedPoints(points) {
    var unchanged =
      points.length === this.SelectedPoints.length &&
      points.every(function (pointId, i) {
        return pointId === this.SelectedPoints[i];
      }, this);
    this.SelectedPoints = points.slice();
    if (this.Plot === undefined || unchanged) return;

    this.Plot.data.datasets = this.Distributions.datasets.concat(
      this.SelectedPointsDatasets()
    );
    this.Plot.update("none");
  }

  GetSplit() {
    if (this.Data.perYear) return { mode: "year" };
    if (this.SplitMode === "date" && this.SplitDate)
      return { mode: "date", date: new Date(this.SplitDate + "T00:00:00Z") };
    return { mode: this.SplitMode };
  }

  StyleButtons() {
    return DISTRIBUTION_STYLES.map(
      function (style) {
        return {
          text: style.text + (style.type === this.Style ? " ✓" : ""),
          onClick: function () {
            this.Style = style.type;
            this.Render();
          },
        };
      }.bind(this)
    );
  }

  // The split select, and the date of the "At date" split
  SplitControls() {
    var perYear = this.Data.perYear;
    var select = $('<select class="form-select form-select-sm plotToolbarSelect">')
      .prop("disabled", perYear)
      .attr(
        "title",
        perYear
          ? "Split per year, because \"Same year overlay\" is on"
          : "Split the values of each time series in periods"
      )
      .on(
        "change",
        function () {
          this.SplitMode = select.val();
          var latestYear = this.Distributions.latestYear;
          if (this.SplitMode === "date" && !this.SplitDate && latestYear !== undefined) {
            // Same split as "Latest year vs earlier" to start with
            this.SplitDate = latestYear + "-01-01";
          }
          this.Render();
        }.bind(this)
      );
    if (perYear) {
      select.append($("<option>").text("Per year"));
    } else {
      DISTRIBUTION_SPLITS.forEach(
        function (split) {
          select.append(
            $("<option>")
              .val(split.mode)
              .text(split.text)
              .prop("selected", split.mode === this.SplitMode)
          );
        }.bind(this)
      );
    }

    var controls = [{ element: select }];
    if (!perYear && this.SplitMode === "date") {
      var date = $('<input type="date" class="form-control form-control-sm plotToolbarDate">')
        .val(this.SplitDate || "")
        .on(
          "change",
          function () {
            if (!date.val()) return;
            this.SplitDate = date.val();
            this.Render();
          }.bind(this)
        );
      controls.push({ element: date });
    }
    return controls;
  }
}
