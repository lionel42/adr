// ------------------------------------------------------------------------------
// This control is used to flag data selected in the QATool
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

// The highest flag of a point is one of `flags` (kept as `.flags`, see
// ignoreOwnFlags)
function HighestFlagIn(flags) {
  var matches = function (flagValues) {
    return flags.includes(Math.max.apply(null, flagValues));
  };
  matches.flags = flags;
  return matches;
}

// A point has one of `flags` among all its flags (kept as `.flags`, see
// ignoreOwnFlags)
function HasFlagIn(flags) {
  var matches = function (flagValues) {
    return flagValues.some((flag) => flags.includes(flag));
  };
  matches.flags = flags;
  return matches;
}

// A flag EBAS considers valid (window.ebasFlagValidity, from the page). Flags EBAS
// doesn't know are not.
function IsValidFlag(flag) {
  return flag === 0 || (window.ebasFlagValidity || {})[flag] === "V";
}

// EBAS flags of calibration runs: avoca's CALIBRATION flag is exported as 683, and
// 685 and 980 are read back as CALIBRATION (avoca/bindings/ebas_flags.py)
const CALIBRATION_FLAGS = [683, 685, 980];

// The choices of the flag filter: key -> label, description, and either which
// points it shows ("Show: ...") or which runs it hides ("Hide: ...", all the other
// points are shown). Both are functions of the values of a point's flags (a point
// without flags has [0]). To hide another kind of run, add a `hide` entry.
// ignoreOwnFlags: for a filter showing one kind of flag (`show` made with
// HighestFlagIn or HasFlagIn): all the points shown have its flags, so their markers
// don't show them, only their other flags (e.g. a calibration run also flagged
// invalid is drawn as invalid).
const FlagFilters = {
  All: { label: "All", title: "All points", show: () => true },
  Valid: {
    label: "Valid",
    title: "Points whose flags are all valid according to EBAS",
    show: (flagValues) => flagValues.every(IsValidFlag),
  },
  LocalEvents: {
    label: "Local events",
    title: "Points with highest flag 559",
    show: HighestFlagIn([559]),
    ignoreOwnFlags: true,
  },
  SamplingPeriod: {
    label: "Sampling period",
    title: "Points with highest flag 653 or 654",
    show: HighestFlagIn([653, 654]),
    ignoreOwnFlags: true,
  },
  SecondaryStandardGasMeasurement: {
    label: "Secondary standard gas measurement",
    title: "Points with highest flag 685",
    show: HighestFlagIn([685]),
    ignoreOwnFlags: true,
  },
  BelowDetectionLimit: {
    label: "Below detection limit",
    title: "Points with highest flag 147",
    show: HighestFlagIn([147]),
    ignoreOwnFlags: true,
  },
  CalibrationRunsOnly: {
    label: "Calibration runs",
    title:
      "Only the points with flag 683 (calibration), 685 (secondary standard gas) " +
      "or 980 (missing due to calibration), whatever their other flags",
    show: HasFlagIn(CALIBRATION_FLAGS),
    ignoreOwnFlags: true,
  },
  CalibrationRuns: {
    label: "Calibration runs",
    title:
      "All points except those with flag 683 (calibration), 685 (secondary standard " +
      "gas) or 980 (missing due to calibration), whatever their other flags",
    hide: HasFlagIn(CALIBRATION_FLAGS),
  },
};

// ignoreOwnFlags needs the flags of `show` (HighestFlagIn or HasFlagIn): fail when
// the page loads rather than silently showing the filter's own flags
Object.keys(FlagFilters).forEach(function (key) {
  var filter = FlagFilters[key];
  if (filter.ignoreOwnFlags && !(filter.show && Array.isArray(filter.show.flags)))
    throw new Error(
      "Flag filter '" + key + "': ignoreOwnFlags needs `show` made with " +
        "HighestFlagIn or HasFlagIn"
    );
});

// The flag filter of the plots: one choice, "Show: ..." or "Hide: ..."
class CtlFlagFilters extends BaseControl {
  constructor(container) {
    super(container);
    this.html =
      '<select class="form-select form-select-sm" id="FlagFilterSelect" title="Which points the plots show, by their flags">' +
      Object.keys(FlagFilters)
        .map(function (key) {
          var filter = FlagFilters[key];
          return $("<option>")
            .val(key)
            .attr("title", filter.title)
            .text((filter.hide ? "Hide: " : "Show: ") + filter.label)
            .prop("outerHTML");
        })
        .join("") +
      "</select>";
    this.InjectHtml();
  }

  // The flags the markers don't show for the chosen filter (see ignoreOwnFlags)
  getMarkerIgnoredFlags() {
    var filter = FlagFilters[$("#FlagFilterSelect").val()] || FlagFilters.All;
    return filter.ignoreOwnFlags ? filter.show.flags : [];
  }

  // A function telling whether a point is shown (see PlottingUtils.IsShown)
  getFlagsToShow() {
    var filter = FlagFilters[$("#FlagFilterSelect").val()] || FlagFilters.All;
    if (filter.hide)
      return function (flagValues) {
        return !filter.hide(flagValues);
      };
    return filter.show;
  }
}
