// ------------------------------------------------------------------------------
// This control will render a stack plot using Chart.js
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

const STACK_PLOT_RANGE_BUTTONS = [
  { text: "1m", months: 1 },
  { text: "3m", months: 3 },
  { text: "6m", months: 6 },
  { text: "1y", months: 12 },
  { text: "All", months: null },
];

class CtlStackPlot extends CtlPlot {
  // Will render the stack plot. yAxes: one y scale per substance
  // (PlottingUtils.SetupYAxis), else a single untitled one.
  Render(yAxes) {
    var scales = jQuery.extend(
      {
        x: {
          type: "time",
          adapters: { date: { zone: "UTC" } },
          ticks: { maxRotation: 0 },
        },
      },
      yAxes ? yAxes.scales : { y: { type: "linear" } }
    );

    this.CreateChart({
      type: "line",
      scales: scales,
      zoomMode: "x",
      interactionAxis: "x",
      selectablePoints: true,
      toolbarButtons: STACK_PLOT_RANGE_BUTTONS.map(
        function (range) {
          return {
            text: range.text,
            onClick: function () {
              this.ShowRange(range.months);
            },
          };
        }.bind(this)
      ),
      tooltipLabel: function (point, dataset) {
        return [
          dataset.label,
          PlottingUtils.FormatTime(point.time) + ", " + point.y,
          "",
          "Flag: " + point.flag,
          "Comment:",
        ].concat(CtlPlot.CommentLines(point.comment));
      },
    });
  }
}
