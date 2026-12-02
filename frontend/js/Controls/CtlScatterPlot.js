// ------------------------------------------------------------------------------
// This control will render a scatter plot using Chart.js
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

class CtlScatterPlot extends CtlPlot {
  constructor(container, onPointSelect, contextMenuClick) {
    super(container, onPointSelect, contextMenuClick);
  }
  // Will render the scatter plot. axes: PlottingUtils.SetupAxisForScatterPlot
  Render(axes) {
    var scales = jQuery.extend({}, axes.x.scales, axes.y.scales);

    this.CreateChart({
      type: "scatter",
      scales: scales,
      zoomMode: "xy",
      interactionAxis: "xy",
      selectablePoints: true,
      tooltipLabel: function (point) {
        return [
          point.substancex + " " + point.x + ", " + point.substancey + " " + point.y,
          "",
          "Flag: " + point.flag,
          "Comments:",
        ].concat(CtlPlot.CommentLines(point.comment));
      },
    });
  }
  GetPointIds(point) {
    return point.id.split(";");
  }
}
