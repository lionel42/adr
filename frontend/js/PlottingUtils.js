// ------------------------------------------------------------------------------
// This file holds some useful utilities to help with plotting
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

// Setup namespace
PlottingUtils = {};

// Chart.js draws its cross ("crossRot") with arms `radius` long; markers are
// sized by the box they span, so a cross gets radius * sqrt(2)
var CROSS_RADIUS = 8 * Math.SQRT2;

// How a point is drawn (Chart.js point style options, see CtlPlot.BuildDataset),
// depending on its highest flag. `color` is the series color.
PlottingUtils.PointStyle = function (flag, color) {
  if (flag === 0) {
    return { pointStyle: "circle", radius: 3, backgroundColor: color, borderColor: color, borderWidth: 0 };
  }
  if (flag === 2) {
    return { pointStyle: "crossRot", radius: CROSS_RADIUS, backgroundColor: color, borderColor: color, borderWidth: 2 };
  }
  if (flag === 999) {
    return { pointStyle: "crossRot", radius: CROSS_RADIUS, backgroundColor: NEUTRAL_COLOR, borderColor: NEUTRAL_COLOR, borderWidth: 2 };
  }
  if (flag === 147 || flag === 458) {
    return { pointStyle: "circle", radius: 3, backgroundColor: NEUTRAL_COLOR, borderColor: NEUTRAL_COLOR, borderWidth: 0 };
  }
  if (flag === 1) {
    return { pointStyle: "circle", radius: 4, backgroundColor: "transparent", borderColor: color, borderWidth: 2 };
  }
  return { pointStyle: "triangle", radius: 6, backgroundColor: "orange", borderColor: NEUTRAL_COLOR, borderWidth: 0 };
};

// What a time series' values are: the substance, with the variable when it isn't
// the concentration, e.g. "ethane" or "ethane (Peak area)"
PlottingUtils.ValuesName = function (timeSeries) {
  if (!timeSeries.Variable || timeSeries.Variable === DEFAULT_VARIABLE)
    return timeSeries.Substance;
  return timeSeries.Substance + " (" + timeSeries.VariableLabel + ")";
};

// Longest dataset name shown in the plots (legends, categories); longer ones,
// e.g. of NAS files, are shortened in the middle
const MAX_DATASET_NAME_LENGTH = 20;

// The dataset name, shortened in the middle if too long: the start (station,
// dates) and the end (e.g. the level of a NAS file) stay readable
PlottingUtils.ShortDatasetName = function (name) {
  if (name.length <= MAX_DATASET_NAME_LENGTH) return name;
  var keep = MAX_DATASET_NAME_LENGTH - 1;
  var start = Math.ceil(keep / 2);
  return name.slice(0, start) + "…" + name.slice(name.length - (keep - start));
};

// Separator of the parts of a name in the plots, e.g. "AAA_2023 · ethane · Peak area"
const NAME_SEPARATOR = " · ";

// Name of a time series in legends and categories: its dataset, substance and
// variable, but only the parts that differ between `allTimeSeries` (the plotted
// ones), to keep the names short: e.g. "ethane" and "propane" for two substances
// of one dataset. If none differ (e.g. a single time series), its substance (and
// variable when not the concentration).
PlottingUtils.SeriesName = function (timeSeries, allTimeSeries = [timeSeries]) {
  return PlottingUtils.SeriesNameParts(timeSeries, allTimeSeries).join(NAME_SEPARATOR);
};

// The texts of the parts of SeriesName
PlottingUtils.SeriesNameParts = function (timeSeries, allTimeSeries = [timeSeries]) {
  return PlottingUtils.NameKeys(timeSeries, allTimeSeries).map(function (key) {
    return PlottingUtils.PartText(timeSeries, key);
  });
};

// The fields of a time series that make up its name, in order
const NAME_KEYS = ["DatasetId", "Substance", "Variable"];

// The text of one part (a NAME_KEYS field) of a time series' name
PlottingUtils.PartText = function (timeSeries, key) {
  if (key === "DatasetId") return PlottingUtils.ShortDatasetName(timeSeries.Name || "");
  if (key === "Substance") return timeSeries.Substance;
  return timeSeries.VariableLabel;
};

// The parts (NAME_KEYS fields) of SeriesName: those that differ between
// `allTimeSeries`; if none, the substance (and the variable when not the
// concentration)
PlottingUtils.NameKeys = function (timeSeries, allTimeSeries) {
  var keys = NAME_KEYS.filter(function (key) {
    return allTimeSeries.some(function (other) {
      return other[key] != timeSeries[key];
    });
  });
  if (keys.length > 0) return keys;
  if (timeSeries.Variable && timeSeries.Variable !== DEFAULT_VARIABLE)
    return ["Substance", "Variable"];
  return ["Substance"];
};

// Name of a scatter plot pair (x vs y): the parts both have once, then what
// differs, e.g. "propane · Peak area vs Retention time"
PlottingUtils.PairName = function (xSeries, ySeries, allTimeSeries) {
  var keys = PlottingUtils.NameKeys(xSeries, allTimeSeries).concat(
    PlottingUtils.NameKeys(ySeries, allTimeSeries)
  );
  var common = [];
  var xOnly = [];
  var yOnly = [];
  NAME_KEYS.filter(function (key) {
    return keys.includes(key);
  }).forEach(function (key) {
    if (xSeries[key] == ySeries[key]) {
      common.push(PlottingUtils.PartText(xSeries, key));
    } else {
      xOnly.push(PlottingUtils.PartText(xSeries, key));
      yOnly.push(PlottingUtils.PartText(ySeries, key));
    }
  });
  // Like a single time series, a pair names at least its substance
  if (common.length === 0 && xSeries.Substance == ySeries.Substance)
    common.push(xSeries.Substance);
  // The same time series twice
  if (xOnly.length === 0) xOnly = yOnly = [common.join(NAME_SEPARATOR)];
  else if (common.length > 0) xOnly.unshift(common.join(NAME_SEPARATOR));
  return xOnly.join(NAME_SEPARATOR) + " vs " + yOnly.join(NAME_SEPARATOR);
};

// Chart.js linear scale titled `title` in `color`. `suggestedMin`: the scale
// starts there at the latest, but extends below it to show lower values (a hard
// `min` would hide them, and limit the other scale to the points above it).
PlottingUtils.Scale = function (title, color, position, drawGrid, suggestedMin) {
  return {
    type: "linear",
    position: position,
    suggestedMin: suggestedMin,
    grid: { drawOnChartArea: drawGrid },
    title: { display: true, text: title, color: color },
  };
};

// Scale id of the index-th x/y axis: "x", "x1", "x2", ...
PlottingUtils.AxisId = function (prefix, index) {
  return index > 0 ? prefix + index : prefix;
};

// Scales of a plot and which one each time series uses:
// { scales: {scale id: scale}, keys: {key: scale id}, ids: [scale id per time series] }
PlottingUtils.NewAxes = function () {
  return { scales: {}, keys: {}, ids: [] };
};

// Puts the time series at `index` on the scale of `key`, adding the scale (on
// alternating sides) for the first time series with that key
PlottingUtils.AddAxis = function (axes, prefix, index, key, title, color, suggestedMin) {
  if (axes.keys[key] === undefined) {
    var count = Object.keys(axes.keys).length;
    var sides = prefix === "x" ? ["bottom", "top"] : ["left", "right"];
    var id = PlottingUtils.AxisId(prefix, count);
    axes.keys[key] = id;
    axes.scales[id] = PlottingUtils.Scale(title, color, sides[count % 2], count === 0, suggestedMin);
  }
  axes.ids[index] = axes.keys[key];
};

// The y scales of the stack plot: one per variable (a concentration and a peak
// area can't share an axis), or with `perSubstance` one per substance and
// variable. undefined when a single untitled axis does (one variable).
PlottingUtils.SetupYAxis = function (selectedTimeSeries, perSubstance) {
  var axes = PlottingUtils.NewAxes();
  selectedTimeSeries.forEach(function (timeSeries, index) {
    if (perSubstance) {
      PlottingUtils.AddAxis(
        axes,
        "y",
        index,
        timeSeries.Substance + "|" + timeSeries.Variable,
        PlottingUtils.ValuesName(timeSeries),
        timeSeries.Color
      );
    } else {
      PlottingUtils.AddAxis(
        axes,
        "y",
        index,
        timeSeries.Variable,
        timeSeries.VariableLabel,
        NEUTRAL_COLOR
      );
    }
  });
  if (!perSubstance && Object.keys(axes.keys).length === 1) return undefined;
  return axes;
};

// Scatter plot scales: x for the first time series of each pair, y for the
// second, one per substance and variable. Returns { x: axes, y: axes } (NewAxes),
// indexed by the first time series of each pair.
PlottingUtils.SetupAxisForScatterPlot = function (selectedTimeSeries) {
  var x = PlottingUtils.NewAxes();
  var y = PlottingUtils.NewAxes();
  var key = function (timeSeries) {
    return timeSeries.Substance + "|" + timeSeries.Variable;
  };
  for (var i = 0; i < selectedTimeSeries.length; i = i + 2) {
    var xSeries = selectedTimeSeries[i];
    var ySeries = selectedTimeSeries[i + 1];
    PlottingUtils.AddAxis(x, "x", i, key(xSeries), PlottingUtils.ValuesName(xSeries), xSeries.Color, 0);
    PlottingUtils.AddAxis(y, "y", i, key(ySeries), PlottingUtils.ValuesName(ySeries), ySeries.Color);
  }
  // A single axis needs no color to tell it apart
  [x, y].forEach(function (axes) {
    var ids = Object.keys(axes.scales);
    if (ids.length === 1) axes.scales[ids[0]].title.color = NEUTRAL_COLOR;
  });
  return { x: x, y: y };
};

// A point can now carry any number of flags, not just one. These helpers
// treat "no flags" as equivalent to the old scalar flag value 0 (valid/unflagged).
PlottingUtils.GetFlagValues = function (point) {
  if (!point.flags || point.flags.length === 0) return [0];
  return point.flags.map(function (flag) {
    return flag.value;
  });
};

// Whether a point passes the flag filter `flagsToShow` (a function of the point's
// flag values, see CtlFlagFilters; undefined shows every point)
PlottingUtils.IsShown = function (point, flagsToShow) {
  return !flagsToShow || flagsToShow(PlottingUtils.GetFlagValues(point));
};

// The highest flag of a point; `ignoredFlags` (optional) don't count (0 if the
// point has no other flag)
PlottingUtils.GetHighestFlagValue = function (point, ignoredFlags = []) {
  var flags = PlottingUtils.GetFlagValues(point).filter(function (flag) {
    return !ignoredFlags.includes(flag);
  });
  return Math.max.apply(null, flags.concat([0]));
};

// Human-readable summary of a point's flags/comments, used for tooltips
PlottingUtils.FormatFlags = function (point) {
  if (!point.flags || point.flags.length === 0) return "None";
  return point.flags
    .map(function (flag) {
      return GetFlagLabel(flag.value, onlyNumber = true);
    })
    .join(", ");
};

// The comment texts of a point, one per tooltip line (plain text: Chart.js
// draws tooltips on the canvas, it doesn't interpret HTML)
PlottingUtils.FormatComments = function (point) {
  return (point.comments || []).map(function (comment) {
    return comment.text;
  });
};

// The loaded data (see LoadPlotData in QATool.js) of a dataset's substance and
// variable. Substance names are case-sensitive (CO and Co are different).
PlottingUtils.GetTimeSeriesById = function (plots, id, substance, variable) {
  for (var i = 0; i < plots.length; i++) {
    if (
      plots[i].DatasetId === id &&
      plots[i].Substance === substance &&
      plots[i].Variable === variable
    )
      return jQuery.extend({}, plots[i]);
  }
};

// Reference (leap) year that per-year series get remapped onto so that
// different years can be overlaid on the same day-of-year x-axis.
PlottingUtils.SplitByYearReferenceYear = 2000;

// Takes a Date and returns a new Date with the same month/day/time but moved
// onto PlottingUtils.SplitByYearReferenceYear, so points from different years
// line up on the same x-axis.
PlottingUtils.RemapDateToReferenceYear = function (date) {
  return new Date(
    Date.UTC(
      PlottingUtils.SplitByYearReferenceYear,
      date.getUTCMonth(),
      date.getUTCDate(),
      date.getUTCHours(),
      date.getUTCMinutes(),
      date.getUTCSeconds()
    )
  );
};

// A time from the server ("2023-01-01T00:56:59Z") as a Date. The format with "Z"
// is read the same by every browser, and much faster than with luxon.
PlottingUtils.ParseTime = function (time) {
  return new Date(time);
};

// The start time of a loaded sample as a Date, parsed once: drawing again (e.g.
// after flagging) doesn't parse it again. A refresh loads new samples.
PlottingUtils.SampleTime = function (sample) {
  if (sample._time === undefined) sample._time = PlottingUtils.ParseTime(sample.startTime);
  return sample._time;
};

// A Date as shown in the tooltips: "2023-01-01 00:56:59" (UTC)
PlottingUtils.FormatTime = function (date) {
  return date.toISOString().slice(0, 19).replace("T", " ");
};

// Splits a single series' data (already built by SetupTimeSeries) into one
// series per calendar year found in the data, with every year's points
// remapped onto the same reference year so they overlay on the x-axis.
PlottingUtils.SplitSeriesByYear = function (series, baseColor) {
  var byYear = {};
  var years = [];

  series.data.forEach(function (point) {
    if (!(point.x instanceof Date)) return;
    var year = point.x.getUTCFullYear();
    if (!byYear[year]) {
      byYear[year] = [];
      years.push(year);
    }
    byYear[year].push(point);
  });

  years.sort();

  return years.map(function (year, yearIndex) {
    var yearSeries = jQuery.extend({}, series);
    yearSeries.label = series.label + NAME_SEPARATOR + year;
    yearSeries.color = ColorLuminance(
      baseColor,
      -0.5 + (yearIndex * 1.0) / Math.max(years.length - 1, 1)
    );
    yearSeries.data = byYear[year].map(function (point) {
      var remappedPoint = jQuery.extend({}, point);
      remappedPoint.x = PlottingUtils.RemapDateToReferenceYear(point.x);
      return remappedPoint;
    });
    return yearSeries;
  });
};

// The values of each time series as distributions, for CtlDistributionPlot: one
// category per time series, or per part of it with a split, on the y scales of
// `yAxes` (SetupYAxis; undefined for a single one). Missing values and values
// that don't pass the flag filter flagsToShow are left out.
// split: { mode, date }, mode one of
//   "none": all values together
//   "year": one part per year
//   "latest": the latest year of the plotted data vs the years before
//   "date": before vs from `date` (a Date, UTC)
// Returns { labels, datasets, scales, latestYear }.
PlottingUtils.SetupDistributions = function (
  data,
  selectedTimeSeries,
  yAxes,
  flagsToShow = undefined,
  split = { mode: "none" }
) {
  // The values of each time series, with their time
  var series = selectedTimeSeries.map(function (timeSeries) {
    var plot = PlottingUtils.GetTimeSeriesById(
      data,
      timeSeries.DatasetId,
      timeSeries.Substance,
      timeSeries.Variable
    );
    // All the points with a value (to place the selected ones), and those the
    // flag filter shows (the distributions)
    var allPoints = plot.Data.filter(function (point) {
      return point.value !== null && point.value !== undefined;
    }).map(function (point) {
      return {
        id: point.id,
        time: PlottingUtils.SampleTime(point),
        value: point.value,
        shown: PlottingUtils.IsShown(point, flagsToShow),
      };
    });
    var points = allPoints.filter(function (point) {
      return point.shown;
    });
    return { timeSeries: timeSeries, allPoints: allPoints, points: points, categories: [] };
  });

  var latestYear = undefined;
  series.forEach(function (s) {
    s.points.forEach(function (point) {
      var year = point.time.getUTCFullYear();
      if (latestYear === undefined || year > latestYear) latestYear = year;
    });
  });

  var categories = [];
  series.forEach(function (s, index) {
    var parts = PlottingUtils.SplitPoints(s.points, split, latestYear);
    parts.forEach(function (part, partIndex) {
      var values = s.points.filter(part.contains).map(function (point) {
        return point.value;
      });
      s.categories.push({ index: categories.length, contains: part.contains });
      categories.push({
        // One label line per part of the time series' name (narrow categories),
        // then the part of the split and its number of values
        label: PlottingUtils.SeriesNameParts(s.timeSeries, selectedTimeSeries).concat([(part.label ? part.label + " " : "") + "(n=" + values.length + ")"]),
        values: values,
        color: PlottingUtils.PartColor(s.timeSeries.Color, split.mode, partIndex, parts.length),
        yAxisID: yAxes ? yAxes.ids[index] : "y",
      });
    });
  });

  // One dataset per y scale, with the values of its categories (others empty)
  var datasets = {};
  categories.forEach(function (category, index) {
    var dataset = datasets[category.yAxisID];
    if (dataset === undefined) {
      dataset = datasets[category.yAxisID] = {
        label: yAxes ? yAxes.scales[category.yAxisID].title.text : "",
        yAxisID: category.yAxisID,
        // A category's box takes the whole slot instead of sharing it per dataset
        grouped: false,
        data: categories.map(function () {
          return [];
        }),
        backgroundColor: [],
        borderColor: [],
        borderWidth: 1,
        outlierRadius: 2,
      };
    }
    dataset.data[index] = category.values;
    dataset.backgroundColor[index] = category.color + "99";
    dataset.borderColor[index] = category.color;
  });

  // Box plots start their axes at 0 like bars; distributions fit their values
  var yScales = yAxes ? yAxes.scales : { y: { type: "linear" } };
  var scales = { x: { type: "category" } };
  Object.keys(yScales).forEach(function (id) {
    scales[id] = jQuery.extend({}, yScales[id], { beginAtZero: false, grace: "5%" });
  });

  return {
    labels: categories.map(function (category) {
      return category.label;
    }),
    datasets: Object.values(datasets),
    scales: scales,
    latestYear: latestYear,
    // To place points (see DistributionMarkers): per time series, its points and
    // its categories ({index, contains(point)}), with its y scale
    series: series.map(function (s, index) {
      return {
        points: s.allPoints,
        categories: s.categories,
        yAxisID: yAxes ? yAxes.ids[index] : "y",
      };
    }),
  };
};

// The points of `pointIds` (e.g. the selected points) in the distributions of
// SetupDistributions, at their value in the category (time series and part)
// they belong to, also when the flag filter hides them: one Chart.js scatter
// dataset per y scale, drawn over the distributions
PlottingUtils.DistributionMarkers = function (distributions, pointIds, style) {
  var wanted = new Set(pointIds);
  var datasets = {};
  distributions.series.forEach(function (s) {
    s.points.forEach(function (point) {
      if (!wanted.has(point.id)) return;
      var category = s.categories.find(function (c) {
        return c.contains(point);
      });
      if (category === undefined) return;
      var dataset = datasets[s.yAxisID];
      if (dataset === undefined) {
        dataset = datasets[s.yAxisID] = jQuery.extend(
          {
            type: "scatter",
            label: "Selected points",
            yAxisID: s.yAxisID,
            data: [],
            // x is the index of the category: given as is (Chart.js would parse a
            // number on a category axis as the point's position in the dataset)
            parsing: false,
            // On top of the distributions
            order: -1,
            tooltip: {
              callbacks: {
                label: function (ctx) {
                  return (
                    "Selected point: " +
                    PlottingUtils.FormatTime(ctx.raw.time) +
                    ", " +
                    ctx.raw.y
                  );
                },
              },
            },
          },
          style
        );
      }
      dataset.data.push({ x: category.index, y: point.value, time: point.time });
    });
  });
  // Unparsed data must be sorted by x
  return Object.values(datasets).map(function (dataset) {
    dataset.data.sort(function (a, b) {
      return a.x - b.x;
    });
    return dataset;
  });
};

// Splits points ({time, value}) into parts ({label, contains(point)}) as
// described in SetupDistributions, the earlier parts first. `contains` also
// places points that were not split (e.g. a selected point the filter hides).
PlottingUtils.SplitPoints = function (points, split, latestYear) {
  var year = function (point) {
    return point.time.getUTCFullYear();
  };

  if (split.mode === "year") {
    var years = [];
    points.forEach(function (point) {
      if (years.indexOf(year(point)) < 0) years.push(year(point));
    });
    return years.sort().map(function (y) {
      return {
        label: String(y),
        contains: function (point) {
          return year(point) === y;
        },
      };
    });
  }

  if (split.mode === "latest" && latestYear !== undefined) {
    return [
      {
        label: "before " + latestYear,
        contains: function (point) {
          return year(point) < latestYear;
        },
      },
      {
        label: String(latestYear),
        contains: function (point) {
          return year(point) === latestYear;
        },
      },
    ];
  }

  if (split.mode === "date" && split.date) {
    var day = split.date.toISOString().slice(0, 10);
    return [
      {
        label: "before " + day,
        contains: function (point) {
          return point.time < split.date;
        },
      },
      {
        label: "from " + day,
        contains: function (point) {
          return point.time >= split.date;
        },
      },
    ];
  }

  return [
    {
      label: "",
      contains: function () {
        return true;
      },
    },
  ];
};

// Color of a part of a time series: per year in shades of the series color (as in
// the stack plot), the earlier part of a two-part split lighter
PlottingUtils.PartColor = function (color, mode, partIndex, partCount) {
  if (mode === "year")
    return ColorLuminance(color, -0.5 + partIndex / Math.max(partCount - 1, 1));
  if (partCount === 2 && partIndex === 0) return ColorLuminance(color, 0.4);
  return color;
};

// The loaded time series (see plotData in QATool.js) of the selected ones, in
// their order, with the color of their row
PlottingUtils.SelectedPlotData = function (data, selectedTimeSeries) {
  return selectedTimeSeries.map(function (selected) {
    var plot = PlottingUtils.GetTimeSeriesById(
      data,
      selected.DatasetId,
      selected.Substance,
      selected.Variable
    );
    plot.Color = selected.Color;
    return plot;
  });
};

// Organises the loaded data into series for the plot controls: Chart.js datasets
// ({label, data, color, xAxisID, yAxisID, order}) whose points carry their
// values, tooltip texts and `style` (PlottingUtils.PointStyle).
// options:
//   scatterPlot: pairs the time series (1 vs 2, 3 vs 4...) into x/y points
//   yAxes / xAxes: from SetupYAxis / SetupAxisForScatterPlot, to put each series
//     on the scale of its substance
//   isReversed: the first series drawn on top
//   flagsToShow: the flag filter (see PlottingUtils.IsShown)
//   ignoredFlags: flags not shown by the markers (e.g. those of the flag filter,
//     which all the points shown have): the marker shows the point's other flags
//   splitByYear: one series per year (not for the scatter plot)
PlottingUtils.SetupTimeSeries = function (data, selectedTimeSeries, options = {}) {
  var scatterPlot = !!options.scatterPlot;
  var yAxes = options.yAxes;
  var xAxes = options.xAxes;
  var flagsToShow = options.flagsToShow;
  var ignoredFlags = options.ignoredFlags || [];
  var seriesData = [];
  var plotData = PlottingUtils.SelectedPlotData(data, selectedTimeSeries);

  for (var i = 0; i < plotData.length; scatterPlot ? (i += 2) : i++) {
    // Chart.js draws lower orders on top: by default later series on top
    var series = {
      order: options.isReversed ? i : -i,
      color: plotData[i].Color,
      data: [],
    };

    if (yAxes !== undefined) series.yAxisID = yAxes.ids[i];
    if (scatterPlot && xAxes !== undefined) series.xAxisID = xAxes.ids[i];

    // Series name
    series.label = scatterPlot
      ? PlottingUtils.PairName(selectedTimeSeries[i], selectedTimeSeries[i + 1], selectedTimeSeries)
      : PlottingUtils.SeriesName(selectedTimeSeries[i], selectedTimeSeries);

    // The value of a sample, or null when the flag filter hides it. The loaded
    // data is not changed, so another filter can be drawn without reloading.
    var shownValue = function (sample) {
      return PlottingUtils.IsShown(sample, flagsToShow) ? sample.value : null;
    };

    // The samples of each point: one; for the scatter plot, the samples of both
    // series at the same time (their data may differ after a refresh)
    var xData = plotData[i].Data;
    var yData = xData;
    var namex, namey; // for the scatter plot tooltip
    if (scatterPlot) {
      var pairs = PlottingUtils.PairByTime(plotData[i].Data, plotData[i + 1].Data);
      xData = pairs.x;
      yData = pairs.y;
      namex = PlottingUtils.ValuesName(selectedTimeSeries[i]);
      namey = PlottingUtils.ValuesName(selectedTimeSeries[i + 1]);
    }

    for (var j = 0; j < xData.length; j++) {
      var samples = scatterPlot ? [xData[j], yData[j]] : [xData[j]];
      var point = {
        y: shownValue(yData[j]),
        id: samples.map((sample) => sample.id).join(";"),
        flag: samples.map(PlottingUtils.FormatFlags).join(" / "),
        comment: [].concat(...samples.map(PlottingUtils.FormatComments)),
        // Marker: by the highest flag (of both samples in a scatter plot)
        style: PlottingUtils.PointStyle(
          Math.max(
            ...samples.map((sample) => PlottingUtils.GetHighestFlagValue(sample, ignoredFlags))
          ),
          plotData[i].Color
        ),
      };

      if (scatterPlot) {
        point.x = shownValue(xData[j]);
        point.substancex = namex;
        point.substancey = namey;
      } else {
        point.x = PlottingUtils.SampleTime(xData[j]);
        // The tooltip shows it: x is moved to another year by splitByYear
        point.time = point.x;
      }

      series.data.push(point);
    }

    if (!scatterPlot && options.splitByYear) {
      seriesData.push.apply(
        seriesData,
        PlottingUtils.SplitSeriesByYear(series, plotData[i].Color)
      );
    } else {
      seriesData.push(series);
    }
  }

  return seriesData;
};

// The points of two series of a same dataset at the same times, as two arrays
// of equal length ({ x, y }). Usually both have the same rows in the same order.
PlottingUtils.PairByTime = function (xData, yData) {
  var sameTimes =
    xData.length === yData.length &&
    xData.every(function (point, j) {
      return point.startTime === yData[j].startTime;
    });
  if (sameTimes) return { x: xData, y: yData };

  var yAt = new Map();
  yData.forEach(function (point) {
    yAt.set(point.startTime, point);
  });
  var pairs = { x: [], y: [] };
  xData.forEach(function (point) {
    var other = yAt.get(point.startTime);
    if (other === undefined) return;
    pairs.x.push(point);
    pairs.y.push(other);
  });
  return pairs;
};

// Series of the precision and accuracy of the concentrations (other variables
// have none), for a stack plot. flagsToShow: the flag filter.
PlottingUtils.SetupPrecisionAndAccuracy = function (
  data,
  selectedTimeSeries,
  flagsToShow = undefined
) {
  var seriesData = [];
  var plotData = PlottingUtils.SelectedPlotData(data, selectedTimeSeries);

  for (var i = 0; i < plotData.length; i++) {
    // Uncertainties exist for concentrations only
    if (selectedTimeSeries[i].Variable !== DEFAULT_VARIABLE) continue;

    // No color: the plot control gives each series one of its own
    var seriesPrecision = { data: [] };
    var seriesAccuracy = { data: [] };

    var name = PlottingUtils.SeriesName(selectedTimeSeries[i], selectedTimeSeries);
    seriesPrecision.label = name + NAME_SEPARATOR + "Precision";
    seriesAccuracy.label = name + NAME_SEPARATOR + "Accuracy";

    for (var j = 0; j < plotData[i].Data.length; j++) {
      // Hidden by the flag filter: no values (the loaded data is not changed)
      var shown = PlottingUtils.IsShown(plotData[i].Data[j], flagsToShow);

      var x = PlottingUtils.SampleTime(plotData[i].Data[j]);
      var common = {
        x: x,
        id: plotData[i].Data[j].id,
        substance: plotData[i].Substance,
      };
      seriesPrecision.data.push(
        jQuery.extend({ y: shown ? plotData[i].Data[j].precision : null }, common)
      );
      seriesAccuracy.data.push(
        jQuery.extend({ y: shown ? plotData[i].Data[j].accuracy : null }, common)
      );
    }

    seriesData.push(seriesPrecision);
    seriesData.push(seriesAccuracy);
  }

  return seriesData;
};
