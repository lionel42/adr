// ------------------------------------------------------------------------------
// Shared behavior for plot controls, rendered with Chart.js
// ------------------------------------------------------------------------------

// Colors for series that don't define one (e.g. precision and accuracy)
const DEFAULT_SERIES_COLORS = [
  "#2caffe",
  "#544fc5",
  "#00e272",
  "#fe6a35",
  "#6b8abc",
  "#d568fb",
  "#2ee0ca",
  "#fa4b42",
  "#feb56a",
  "#91e8e1",
];

// How far (in px, beyond the marker radius) a click may land from a point and
// still count as clicking it
const POINT_CLICK_TOLERANCE_PX = 6;

// Mouse movement (in px) between mousedown and mouseup above which the gesture
// is treated as a zoom/pan drag rather than a click
const CLICK_MAX_MOVEMENT_PX = 5;

const SELECTED_POINT_STYLE = {
  radius: 8,
  backgroundColor: "red",
  borderColor: "red",
  borderWidth: 3,
};

const PLOT_HEIGHT_PX = 400;

// Colors of the plots in the light theme, also used for downloaded PNGs
const LIGHT_PLOT_COLORS = {
  background: "#ffffff",
  text: "#666666",
  grid: "rgba(0, 0, 0, 0.1)",
  // Markers and titles drawn in the text color of the theme (black / near white)
  neutral: "#000000",
  hoverBorder: "rgb(100, 100, 100)",
};

// Point styles and scale titles use this instead of a color: drawn as
// PlotColors().neutral, so they stay visible in both themes
const NEUTRAL_COLOR = "neutral";

class CtlPlot {
  Plot = undefined;
  TooltipsEnabled = true;
  // Point ids of the selected points: marked when the chart is built, so a new
  // chart doesn't need another update
  SelectedPoints = [];
  // The elements of the selected points ([dataset index, point index]), drawn
  // over the chart by SelectionPlugin
  SelectedElements = [];
  // True while drawing a PNG to download, which uses the light colors
  Exporting = false;

  constructor(container, onPointSelect, contextMenuClick) {
    this.Container = container;
    this.OnPointSelect = onPointSelect;
    this.ContextMenuClick = contextMenuClick;
    // The colors are looked up when drawing, so a redraw is enough
    $(document).on(
      "themechange",
      function () {
        if (this.Plot !== undefined) this.Plot.update("none");
      }.bind(this)
    );
  }

  // Colors of the plot: those of the theme (Bootstrap's), the light ones for PNGs
  PlotColors() {
    if (this.Exporting || !IsDarkTheme()) return LIGHT_PLOT_COLORS;
    var style = getComputedStyle(document.documentElement);
    var variable = function (name) {
      return style.getPropertyValue(name).trim();
    };
    return {
      background: variable("--bs-body-bg"),
      text: variable("--bs-secondary-color"),
      grid: variable("--bs-border-color-translucent"),
      neutral: variable("--bs-emphasis-color"),
      hoverBorder: variable("--bs-secondary-color"),
    };
  }

  // Chart plugin filling the canvas before drawing (plot background; exported
  // PNGs aren't transparent)
  BackgroundPlugin() {
    var self = this;
    return {
      id: "themeBackground",
      beforeDraw: function (chart) {
        var ctx = chart.ctx;
        ctx.save();
        ctx.fillStyle = self.PlotColors().background;
        ctx.fillRect(0, 0, chart.width, chart.height);
        ctx.restore();
      },
    };
  }

  // Chart plugin drawing the selected points over the chart, in
  // SELECTED_POINT_STYLE, on a canvas of their own (SelectionCanvas): a change of
  // the selection then only draws the selected points again, not the chart (all
  // the points; and an update of the chart resolves the style of every point).
  // Drawn into the chart itself for a PNG.
  SelectionPlugin() {
    var self = this;
    return {
      id: "selectedPoints",
      afterDatasetsDraw: function (chart) {
        if (self.Exporting) self.DrawSelection(chart.ctx);
      },
      afterDraw: function () {
        if (!self.Exporting) self.DrawSelectionCanvas();
      },
    };
  }

  // Chart plugin hiding the tooltip unless TooltipsEnabled: read at each draw,
  // so toggling it needs a redraw, not an update of the chart (the tooltip
  // option `enabled` is only read again on an update)
  TooltipPlugin() {
    var self = this;
    return {
      id: "tooltipSwitch",
      beforeTooltipDraw: function () {
        return self.TooltipsEnabled;
      },
    };
  }

  // Draws the selected points on SelectionCanvas, sized like the chart's canvas
  DrawSelectionCanvas() {
    var canvas = this.SelectionCanvas;
    if (this.Plot === undefined || canvas === undefined) return;
    var chartCanvas = this.Plot.canvas;
    if (canvas.width !== chartCanvas.width) canvas.width = chartCanvas.width;
    if (canvas.height !== chartCanvas.height) canvas.height = chartCanvas.height;
    canvas.style.width = chartCanvas.style.width;
    canvas.style.height = chartCanvas.style.height;

    var ctx = canvas.getContext("2d");
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    var ratio = this.Plot.currentDevicePixelRatio;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    this.DrawSelection(ctx);
  }

  // Draws the selected points (at their element in the chart) with `ctx`
  DrawSelection(ctx) {
    var chart = this.Plot;
    if (chart === undefined || this.SelectedElements.length === 0) return;
    ctx.save();
    Chart.helpers.clipArea(ctx, chart.chartArea);
    ctx.fillStyle = SELECTED_POINT_STYLE.backgroundColor;
    ctx.strokeStyle = SELECTED_POINT_STYLE.borderColor;
    ctx.lineWidth = SELECTED_POINT_STYLE.borderWidth;
    this.SelectedElements.forEach(function (selected) {
      if (!chart.isDatasetVisible(selected[0])) return;
      var element = chart.getDatasetMeta(selected[0]).data[selected[1]];
      if (!element || element.skip) return;
      Chart.helpers.drawPoint(
        ctx,
        {
          pointStyle: element.options.pointStyle,
          rotation: element.options.rotation,
          radius: SELECTED_POINT_STYLE.radius,
          borderWidth: SELECTED_POINT_STYLE.borderWidth,
        },
        element.x,
        element.y
      );
    });
    Chart.helpers.unclipArea(ctx);
    ctx.restore();
  }

  // The elements of the points marked selected (`_selected`, see BuildDataset)
  FindSelectedElements() {
    var elements = [];
    if (this.Plot !== undefined)
      this.Plot.data.datasets.forEach(function (dataset, datasetIndex) {
        dataset.data.forEach(function (point, index) {
          if (point._selected) elements.push([datasetIndex, index]);
        });
      });
    this.SelectedElements = elements;
  }

  // A color, with NEUTRAL_COLOR resolved for the current colors
  ResolveColor(color) {
    return color === NEUTRAL_COLOR ? this.PlotColors().neutral : color;
  }

  // Scale options with the theme's colors; titles without a color of their own
  // (or NEUTRAL_COLOR) in the text color
  ThemedScales(scales) {
    var self = this;
    var themed = {};
    Object.keys(scales).forEach(function (id) {
      var scale = jQuery.extend(true, {}, scales[id]);
      scale.ticks = jQuery.extend(scale.ticks || {}, {
        color: function () {
          return self.PlotColors().text;
        },
      });
      scale.grid = jQuery.extend(scale.grid || {}, {
        color: function () {
          return self.PlotColors().grid;
        },
      });
      if (scale.title) {
        var titleColor = scale.title.color;
        scale.title.color = function () {
          return !titleColor || titleColor === NEUTRAL_COLOR
            ? self.PlotColors().text
            : titleColor;
        };
      }
      themed[id] = scale;
    });
    return themed;
  }

  SetData(data) {
    if (data === undefined) throw "Plot data can not be undefined";

    this.Data = data;
  }

  GetPointIds(point) {
    return [point.id];
  }

  // The Chart.js data of the chart: by default one dataset per series of SetData
  BuildChartData() {
    return { datasets: this.Data.map(this.BuildDataset.bind(this)) };
  }

  // Builds the toolbar + canvas inside the container and creates the chart.
  // settings:
  //   type, scales: Chart.js chart type and scales
  //   toolbarButtons: [{ text, onClick }] or [{ element }] (any jQuery element),
  //     shown left in the toolbar
  //   zoomMode: "x" or "xy" to zoom and pan, omitted for none
  //   interactionAxis: axis to find the points under the mouse with
  //   tooltipLabel(point, dataset): tooltip lines, omitted for Chart.js' default
  //   selectablePoints: points can be clicked (OnPointSelect, ContextMenuClick)
  //   legend: show the legend (default true)
  //
  // A zoom of the chart drawn before is kept (e.g. after flagging, the plots are
  // drawn again with the new flags), unless DiscardZoom was called.
  CreateChart(settings) {
    var zoomToKeep = this.ZoomToKeep(settings.zoomMode);
    this.Destroy();

    var canvas = this.BuildContainer(settings.toolbarButtons || [], !!settings.zoomMode);

    var self = this;
    // Hidden by TooltipPlugin (TooltipsEnabled)
    var tooltip = {};
    if (settings.tooltipLabel) {
      tooltip.callbacks = {
        title: function () {
          return "";
        },
        label: function (ctx) {
          return settings.tooltipLabel(ctx.raw, ctx.dataset);
        },
      };
    }

    var textColor = function () {
      return self.PlotColors().text;
    };
    this.Plot = new Chart(canvas, {
      type: settings.type,
      data: this.BuildChartData(),
      plugins: [this.BackgroundPlugin(), this.SelectionPlugin(), this.TooltipPlugin()],
      options: {
        animation: false,
        responsive: true,
        maintainAspectRatio: false,
        normalized: true,
        interaction: {
          mode: "nearest",
          intersect: false,
          axis: settings.interactionAxis,
        },
        scales: this.ThemedScales(settings.scales),
        plugins: {
          legend: {
            display: settings.legend !== false,
            position: "top",
            align: "start",
            labels: {
              color: textColor,
              // A small dot in the series' color (not the style of its first
              // point, which depends on that point's flag)
              usePointStyle: true,
              boxWidth: 8,
              boxHeight: 8,
              padding: 12,
              // In the order of the time series (Chart.js sorts by drawing order)
              sort: function (a, b) {
                return a.datasetIndex - b.datasetIndex;
              },
              generateLabels: function (chart) {
                return Chart.defaults.plugins.legend.labels
                  .generateLabels(chart)
                  .map(function (item) {
                    var color = chart.data.datasets[item.datasetIndex].seriesColor;
                    if (color) item.fillStyle = item.strokeStyle = self.ResolveColor(color);
                    item.pointStyle = "circle";
                    item.lineWidth = 0;
                    return item;
                  });
              },
            },
          },
          tooltip: tooltip,
          zoom: settings.zoomMode ? this.ZoomOptions(settings.zoomMode) : false,
        },
      },
    });

    // Drawn by Chart.js before this.Plot was set: without the selection
    this.FindSelectedElements();
    this.DrawSelectionCanvas();
    if (settings.selectablePoints) this.BindPointEvents(canvas);
    if (settings.zoomMode) this.RedrawOnlyForDragRectangle(canvas);

    if (zoomToKeep !== null) {
      Object.keys(zoomToKeep).forEach(
        function (scaleId) {
          // The zoom plugin keeps the new chart's full range for "Reset zoom"
          if (this.Plot.scales[scaleId] !== undefined)
            this.Plot.zoomScale(scaleId, zoomToKeep[scaleId], "none");
        }.bind(this)
      );
      this.UpdateResetZoomButton();
    }
  }

  // The zoom plugin updates the whole chart (Chart.js resolves the style of
  // every point again: about a second for 100,000 points) to draw its drag
  // rectangle, at each mouse move of a drag and at the end of a click: a redraw
  // is enough there. So from a mousedown to its mouseup, an update that changes
  // no scale range (unlike the zoom of a drag) is only a redraw.
  RedrawOnlyForDragRectangle(canvas) {
    var chart = this.Plot;
    var update = chart.update.bind(chart);
    var ranges = function () {
      return JSON.stringify(
        Object.values(chart.scales).map(function (scale) {
          return [scale.id, scale.options.min, scale.options.max];
        })
      );
    };
    var rangesAtMouseDown = undefined;
    canvas.addEventListener("mousedown", function () {
      rangesAtMouseDown = ranges();
      // After the zoom plugin's handler of that mouseup (also on the document)
      canvas.ownerDocument.addEventListener(
        "mouseup",
        function () {
          setTimeout(function () {
            rangesAtMouseDown = undefined;
          });
        },
        { once: true }
      );
    });
    chart.update = function (mode) {
      if (mode === "none" && rangesAtMouseDown !== undefined && ranges() === rangesAtMouseDown)
        return chart.render();
      return update(mode);
    };
  }

  // The next chart is drawn unzoomed, e.g. when its axis changes meaning
  DiscardZoom() {
    this.ZoomDiscarded = true;
  }

  // The ranges of the zoomed axes of the current chart ({ scaleId: { min, max } }),
  // to apply to the next one, or null
  ZoomToKeep(zoomMode) {
    var discarded = this.ZoomDiscarded;
    this.ZoomDiscarded = false;
    if (discarded || !zoomMode || this.Plot === undefined || !this.Plot.isZoomedOrPanned())
      return null;
    var zoom = {};
    Object.values(this.Plot.scales).forEach(function (scale) {
      if (zoomMode.includes(scale.axis)) zoom[scale.id] = { min: scale.min, max: scale.max };
    });
    return zoom;
  }

  // Zoom plugin options: drag to zoom, ctrl + wheel to zoom, shift + drag to pan
  ZoomOptions(mode) {
    var self = this;
    return {
      zoom: {
        mode: mode,
        drag: {
          enabled: true,
          threshold: CLICK_MAX_MOVEMENT_PX,
          backgroundColor: "rgba(51,92,173,0.25)",
        },
        wheel: { enabled: true, modifierKey: "ctrl" },
        onZoomComplete: function () {
          self.UpdateResetZoomButton();
        },
      },
      pan: {
        enabled: true,
        mode: mode,
        modifierKey: "shift",
        onPanComplete: function () {
          self.UpdateResetZoomButton();
        },
      },
    };
  }

  BuildContainer(toolbarButtons, zoomable) {
    var container = $("#" + this.Container).empty();
    var toolbar = $('<div class="plotToolbar"></div>');

    toolbarButtons.forEach(
      function (button) {
        toolbar.append(
          button.element || this.CreateToolbarButton(button.text, button.onClick)
        );
      }.bind(this)
    );

    this.ResetZoomButton = this.CreateToolbarButton("Reset zoom", function () {
      this.Plot.resetZoom("none");
      this.UpdateResetZoomButton();
    }).hide();
    if (zoomable) toolbar.append(this.ResetZoomButton);
    toolbar.append(
      this.CreateToolbarButton("Download PNG", this.ExportPng).addClass(
        "plotToolbarRight"
      )
    );

    var canvas = $("<canvas></canvas>");
    // Over the chart, see SelectionPlugin
    var selectionCanvas = $('<canvas class="plotSelectionCanvas"></canvas>');
    this.SelectionCanvas = selectionCanvas[0];
    var canvasWrapper = $('<div class="plotCanvasWrapper"></div>')
      .css("height", PLOT_HEIGHT_PX + "px")
      .append(canvas, selectionCanvas);

    container.append(toolbar, canvasWrapper);
    return canvas[0];
  }

  CreateToolbarButton(text, onClick) {
    return $(
      '<button type="button" class="btn btn-sm btn-outline-secondary"></button>'
    )
      .text(text)
      .on("click", onClick.bind(this));
  }

  UpdateResetZoomButton() {
    if (this.Plot === undefined) return;
    this.ResetZoomButton.toggle(this.Plot.isZoomedOrPanned());
  }

  // Zooms the x-axis to the last `months` months of data, or resets for null
  ShowRange(months) {
    if (this.Plot === undefined) return;

    if (months === null) {
      this.Plot.resetZoom("none");
    } else {
      var maxX = this.GetMaxX();
      if (maxX === undefined) return;
      var minX = luxon.DateTime.fromMillis(maxX, { zone: "utc" })
        .minus({ months: months })
        .toMillis();
      this.Plot.zoomScale("x", { min: minX, max: maxX }, "none");
    }
    this.UpdateResetZoomButton();
  }

  // The x range shown (after zooming or panning), in milliseconds:
  // { min, max }, or undefined when nothing is drawn
  GetShownXRange() {
    if (this.Plot === undefined || this.Plot.scales.x === undefined) return undefined;
    var min = this.Plot.scales.x.min;
    var max = this.Plot.scales.x.max;
    if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) return undefined;
    return { min: min, max: max };
  }

  GetMaxX() {
    var maxX = undefined;
    this.ForEachPoint(function (point) {
      var x = point.x instanceof Date ? point.x.getTime() : point.x;
      if (x !== null && x !== undefined && (maxX === undefined || x > maxX))
        maxX = x;
    });
    return maxX;
  }

  ExportPng() {
    if (this.Plot === undefined) return;

    // Drawn once with the light colors (white background), then as before
    this.Exporting = true;
    this.Plot.update("none");
    var image = this.Plot.toBase64Image("image/png", 1);
    this.Exporting = false;
    this.Plot.update("none");

    var link = document.createElement("a");
    link.href = image;
    link.download = this.Container + ".png";
    link.click();
  }

  // Completes a series of PlottingUtils.SetupTimeSeries into a Chart.js dataset:
  // a fallback color, and point options reading each point's `style`. The
  // selected points are marked (`_selected`), and drawn by SelectionPlugin.
  BuildDataset(series, index) {
    var color =
      series.color || DEFAULT_SERIES_COLORS[index % DEFAULT_SERIES_COLORS.length];

    var selected = new Set(this.SelectedPoints);
    series.data.forEach(
      function (point) {
        point._selected = this.IsSelected(point, selected);
      }.bind(this)
    );

    return jQuery.extend({}, series, {
      seriesColor: color,
      xAxisID: series.xAxisID || "x",
      yAxisID: series.yAxisID || "y",
      order: series.order || 0,
      borderColor: color,
      backgroundColor: color,
      borderWidth: 2,
      pointStyle: this.PointOption(function (s) {
        return s.pointStyle;
      }, "circle"),
      pointRadius: this.PointOption(function (s) {
        return s.radius;
      }, 3),
      pointHoverRadius: this.PointOption(function (s) {
        return s.radius + 1;
      }, 4),
      pointBackgroundColor: this.PointOption(function (s) {
        return s.backgroundColor;
      }, color),
      pointHoverBackgroundColor: this.PointOption(function (s) {
        return s.backgroundColor;
      }, color),
      pointBorderColor: this.PointOption(function (s) {
        return s.borderColor;
      }, color),
      pointHoverBorderColor: this.PointOption(
        function () {
          return this.PlotColors().hoverBorder;
        }.bind(this),
        LIGHT_PLOT_COLORS.hoverBorder
      ),
      pointBorderWidth: this.PointOption(function (s) {
        return s.borderWidth;
      }, 0),
      pointHoverBorderWidth: this.PointOption(function (s) {
        return Math.max(s.borderWidth, 1);
      }, 1),
    });
  }

  // Wraps a getter of the point's style into a Chart.js scriptable option
  // (NEUTRAL_COLOR resolved to the theme's color)
  PointOption(getter, fallback) {
    var self = this;
    return function (ctx) {
      if (!ctx.raw || !ctx.raw.style) return fallback;
      return self.ResolveColor(getter(ctx.raw.style));
    };
  }

  BindPointEvents(canvas) {
    var mouseDownPosition = undefined;
    // Whether the current click was taken as a selection by the contextmenu
    // handler (Ctrl+click on macOS)
    var selectedOnContextMenu = false;

    canvas.addEventListener("mousedown", function (e) {
      mouseDownPosition = { x: e.clientX, y: e.clientY };
      selectedOnContextMenu = false;
    });

    canvas.addEventListener(
      "click",
      function (e) {
        if (selectedOnContextMenu) return;
        // Ignore the click that ends a zoom/pan drag
        if (
          mouseDownPosition !== undefined &&
          Math.hypot(
            e.clientX - mouseDownPosition.x,
            e.clientY - mouseDownPosition.y
          ) > CLICK_MAX_MOVEMENT_PX
        )
          return;

        var point = this.FindPointAtEvent(e);
        if (point !== undefined) this.OnPointSelect.call(point, e);
      }.bind(this)
    );

    canvas.addEventListener(
      "contextmenu",
      function (e) {
        var point = this.FindPointAtEvent(e);
        if (point === undefined) return;
        e.preventDefault();
        // On macOS, Ctrl+click (left button) opens the context menu instead of
        // clicking: it adds the point to the selection, as on other systems
        if (e.button === 0 && e.ctrlKey) {
          selectedOnContextMenu = true;
          this.OnPointSelect.call(point, e);
          return;
        }
        this.ContextMenuClick({ point: point });
      }.bind(this)
    );
  }

  // Returns the data point under the mouse event, if one is close enough
  FindPointAtEvent(e) {
    if (this.Plot === undefined) return undefined;

    var elements = this.Plot.getElementsAtEventForMode(
      e,
      "nearest",
      { intersect: false, axis: "xy" },
      false
    );
    if (elements.length === 0) return undefined;

    var element = elements[0];
    var position = Chart.helpers.getRelativePosition(e, this.Plot);
    var distance = Math.hypot(
      element.element.x - position.x,
      element.element.y - position.y
    );
    var point = this.Plot.data.datasets[element.datasetIndex].data[element.index];
    var radius = point.style ? point.style.radius : 3;
    if (distance > radius + POINT_CLICK_TOLERANCE_PX) return undefined;

    return point;
  }

  ForEachPoint(callback) {
    if (this.Plot === undefined) return;

    this.Plot.data.datasets.forEach(function (dataset) {
      dataset.data.forEach(function (point) {
        callback(point, dataset);
      });
    });
  }

  IsSelected(point, selected) {
    return this.GetPointIds(point).some(function (pointId) {
      return selected.has(pointId);
    });
  }

  // Draws the selection again only if a point changed (e.g. not right after
  // drawing a new chart), not the chart (SelectionPlugin)
  SetSelectedPoints(points) {
    this.SelectedPoints = points.slice();
    if (this.Plot === undefined) return;

    var selected = new Set(points);
    var changed = false;
    this.ForEachPoint(
      function (point) {
        var isSelected = this.IsSelected(point, selected);
        if (point._selected !== isSelected) {
          point._selected = isSelected;
          changed = true;
        }
      }.bind(this)
    );
    if (!changed) return;
    this.FindSelectedElements();
    this.DrawSelectionCanvas();
  }

  // A redraw shows or hides the tooltip of the point under the mouse
  // (TooltipPlugin)
  SetTooltipsEnabled(enabled) {
    if (this.TooltipsEnabled === enabled) return;
    this.TooltipsEnabled = enabled;
    if (this.Plot !== undefined) this.Plot.render();
  }

  // The tooltip lines of a point's comments (PlottingUtils.FormatComments)
  static CommentLines(comment) {
    return (comment || []).filter(function (line) {
      return line.length > 0;
    });
  }

  Destroy() {
    if (this.Plot !== undefined) this.Plot.destroy();
    this.Plot = undefined;
    this.SelectionCanvas = undefined;
    $("#" + this.Container).empty();
  }
}
