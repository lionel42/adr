// ------------------------------------------------------------------------------
// This control is used to flag a range of data points in the QATool
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

class CtlFlagDataRange {
  modalDialogId = "CtlFlagPointsRange";
  modalTitle = "Flag a range of points";
  modalBody =
    "<p><b>Select a dataset:</b></p>" +
    '           <table id="CtlFlagRangeDatasetSelect"></table>' +
    '           <p id="CtlFlagRangeTargetNote" class="text-danger" hidden></p>' +
    '           <div class="d-grid gap-2">' +
    '              <div class="checkbox">' +
    "                  <label>" +
    '                     <input type="checkbox" id="CtlFlagMultipleAllSubstances" >' +
    "                  Flag all substances (will ignore the selected substance)</label>" +
    "              </div>" +
    '             <div class="row">' +
    '                 <div class="col-md-auto" style="width: 110px">' +
    '                     <b class="align-middle">Start (UTC):</b>' +
    "                   </div>" +
    '                 <div class="col">' +
    '                     <div class="mb-3">' +
    '                         <div class="input-group date">' +
    '                             <input type="text" class="form-control" readonly id="CtlFlagRangeStart" placeholder="Date" />' +
    "                         </div>" +
    "                     </div >" +
    "                 </div>" +
    '                 <div class="col">' +
    '                     <div class="mb-3">' +
    '                         <div class="input-group date">' +
    '                             <input type="text" class="form-control" id="CtlFlagRangeStartTime" placeholder="HH:mm[:ss], optional" />' +
    "                         </div>" +
    "                     </div >" +
    "                 </div>" +
    "             </div >" +
    '             <div class="row">' +
    '                 <div class="col-md-auto" style="width: 110px">' +
    '                     <b class="align-middle">End (UTC):</b>' +
    "                 </div>" +
    '                 <div class="col">' +
    '                     <div class="mb-3">' +
    '                         <div class="input-group date">' +
    '                             <input type="text" class="form-control" readonly id="CtlFlagRangeEnd" placeholder="Date" />' +
    "                         </div>" +
    "                     </div >" +
    "                 </div>" +
    '                 <div class="col">' +
    '                     <div class="mb-3">' +
    '                         <div class="input-group date">' +
    '                             <input type="text" class="form-control" id="CtlFlagRangeEndTime" placeholder="HH:mm[:ss], excluded" />' +
    "                         </div>" +
    "                       </div >" +
    "                 </div>" +
    "             </div >" +
    '             <p><button type="button" class="btn btn-sm btn-outline-secondary" id="CtlFlagRangeUseShown">Use the time range shown in the plot</button></p>' +
    '             <p>Flag these points as: <span style="float: right"><select id="CtlFlagPointsRangeFlagSelect">' +
    GetFlagOptionsHtml(true) +
    "             </select ></span></p > " +
    '             <p><a class="btn btn-outline-secondary" data-bs-toggle="collapse" href="#CtlFlagMultipleCollapsableComment" role="button" aria-expanded="false" aria-controls="CtlFlagMultipleCollapsableComment">Optional: Set a comment</a></p>' +
    '             <div class="collapse" id="CtlFlagMultipleCollapsableComment">' +
    '                 <div class="card card-body">' +
    "                     <b>Comment:</b><br />" +
    '                     <textarea id="CtlFlagMultiplePointsCommentBox"></textarea>' +
    "                 </div>" +
    "             </div>" +
    "          </div>";
  modalFooter =
    '           <button type="button" id="CtlFlagPointsRangeBtnSetFlags" class="btn btn-primary">Set flags</button>';

  html = DialogHtml(
    this.modalDialogId,
    this.modalTitle,
    this.modalBody,
    this.modalFooter
  );

  constructor(container, messageContainer, callbackFlagsSet) {
    this.Container = container;
    this.MessageContainer = messageContainer;
    this.CallbackFlagsSet = callbackFlagsSet;

    this.InjectHtml();

    this.Init(container, messageContainer, callbackFlagsSet);
  }

  Init() {
    // Reset all the controls
    this.SelectedStartTime = null;
    this.SelectedEndTime = null;
    $("#CtlFlagRangeDatasetSelect").html("");
    $("#CtlFlagRangeStart").val("");
    $("#CtlFlagRangeEnd").val("");
    $("#CtlFlagRangeStartTime").val("");
    $("#CtlFlagRangeEndTime").val("");
    $("#CtlFlagPointsRangeFlagSelect").val("");
    $("#CtlFlagMultiplePointsCommentBox").val("");
    $(this.Container).on(
      "click",
      "#CtlFlagPointsRangeBtnSetFlags",
      function () {
        this.Save();
      }.bind(this)
    );
    $(this.Container).on(
      "click",
      "#CtlFlagRangeUseShown",
      function () {
        this.UseShownRange();
      }.bind(this)
    );
    $(this.Container).on(
      "change",
      "#CtlFlagMultipleAllSubstances",
      function () {
        this.ShowTargetNote();
      }.bind(this)
    );

    var startTimePicker = new Pikaday({
      field: document.getElementById("CtlFlagRangeStart"),
      onSelect: function (date) {
        $("#CtlFlagRangeStart").val(CtlFlagDataRange.DayString(date));
        this.SelectedStartTime = date;
      }.bind(this),
    });

    var endTimePicker = new Pikaday({
      field: document.getElementById("CtlFlagRangeEnd"),
      onSelect: function (date) {
        $("#CtlFlagRangeEnd").val(CtlFlagDataRange.DayString(date));
        this.SelectedEndTime = date;
      }.bind(this),
    });

    this.StartTimePicker = startTimePicker;
    this.EndTimePicker = endTimePicker;
  }

  InjectHtml() {
    $(this.Container).append(this.html);
  }

  Save() {
    if ($("#CtlFlagPointsRangeFlagSelect").val() === "") {
      new CtlMessageRenderer(this.MessageContainer, "error", "Choose a flag.");
      return;
    }
    // Cancel with error message if end or start date not defined
    if (this.SelectedStartTime == null || this.SelectedEndTime == null) {
      new CtlMessageRenderer(
        this.MessageContainer,
        "error",
        "Select a start and an end date."
      );
      return;
    }

    // Dates and times are in UTC, like the data. The end is excluded: 12:56
    // flags up to 12:55:59. Without time, the start is at 00:00 of its day and
    // the end at 00:00 of the next day (whole days).
    var startDateTime = CtlFlagDataRange.UtcDateTime(
      this.SelectedStartTime, $("#CtlFlagRangeStartTime").val(), 0
    );
    var endDateTime = CtlFlagDataRange.UtcDateTime(
      this.SelectedEndTime, $("#CtlFlagRangeEndTime").val(), 24
    );
    if (startDateTime === null || endDateTime === null) {
      new CtlMessageRenderer(
        this.MessageContainer,
        "error",
        "Enter the times as HH:mm or HH:mm:ss (e.g. 08:30 or 23:59:59), or leave them empty."
      );
      return;
    }
    if (endDateTime <= startDateTime) {
      new CtlMessageRenderer(
        this.MessageContainer,
        "error",
        "The end must be after the start."
      );
      return;
    }

    var selectedDataset = this.TimeSeriesSelect.GetSelectedTimeseries()[0];
    if (selectedDataset === undefined) {
      new CtlMessageRenderer(
        this.MessageContainer,
        "error",
        "Select a time series."
      );
      return;
    }

    var allSubstances = $("#CtlFlagMultipleAllSubstances").is(":checked");
    DisableUntilDone("#CtlFlagPointsRangeBtnSetFlags", $.ajax({
      url: "/QATool/SetFlagsOnDateRange",
      type: "POST",
      data: {
        dataset_id: selectedDataset.DatasetId,
        substance: selectedDataset.Substance,
        allSubstances: allSubstances,
        flag: $("#CtlFlagPointsRangeFlagSelect").val(),
        start: startDateTime.toISOString(),
        end: endDateTime.toISOString(),
        comment: $("#CtlFlagMultiplePointsCommentBox").val(),
      },
      success: function (result) {
        if (result.success) {
          new CtlMessageRenderer(
            this.MessageContainer,
            "success",
            "Flags set."
          );
          HideDialog("CtlFlagPointsRange");
          this.ResetFlag();
          this.CallbackFlagsSet(
            selectedDataset.DatasetId,
            allSubstances ? null : selectedDataset.Substance
          );
        } else {
          new CtlMessageRenderer(
            this.MessageContainer,
            "error",
            result.message
          );
        }
      }.bind(this),
      error: function (jqXHR) {
        new CtlMessageRenderer(
          this.MessageContainer,
          "error",
          AjaxErrorMessage(jqXHR, "Could not set the flags.")
        );
      }.bind(this),
    }));
  }

  // After flags were set: the next range starts without a flag, a comment or
  // "all substances" (the series and the dates stay)
  ResetFlag() {
    $("#CtlFlagPointsRangeFlagSelect").val("");
    $("#CtlFlagMultiplePointsCommentBox").val("");
    $("#CtlFlagMultipleAllSubstances").prop("checked", false);
    SetCollapsed("CtlFlagMultipleCollapsableComment", true);
  }

  // loadedTimeseries: the time series plotted (GetSelectedTimeseries of the
  // page's selection when the data was loaded), [] if none. The first one is
  // preselected: without, the dialog would select the first station's dataset,
  // and the flags would silently go to a dataset the user is not looking at.
  // getShownRange: returns the time range shown in the plot ({ min, max } in
  // milliseconds, UTC) or undefined, for "Use the time range shown in the plot".
  Show(loadedTimeseries, getShownRange) {
    this.LoadedTimeseries = loadedTimeseries || [];
    this.GetShownRange = getShownRange;
    var hasShownRange = getShownRange !== undefined && getShownRange() !== undefined;
    $("#CtlFlagRangeUseShown")
      .prop("disabled", !hasShownRange)
      .attr("title", hasShownRange ? "" : "Plot the data in the stack plot first");
    var plotted = this.LoadedTimeseries[0];
    var preselectionKey = plotted ? plotted.DatasetId + "@" + plotted.Substance : "";
    // (Re)built when the plotted data changed: a series chosen in the dialog
    // stays while the same data is plotted. The dataset list is only fetched once
    // the dialog is actually opened.
    if (this.TimeSeriesSelect === undefined || preselectionKey !== this.PreselectionKey) {
      this.PreselectionKey = preselectionKey;
      $("#CtlFlagRangeDatasetSelect").html("");
      this.TimeSeriesSelect = new CtlTimeseriesSelect(
        "#CtlFlagRangeDatasetSelect",
        this.ShowTargetNote.bind(this),
        plotted
          ? [{ datasetId: String(plotted.DatasetId), substance: plotted.Substance }]
          : undefined
      );
    }

    this.ShowTargetNote();
    // A comment kept from the last opening (not saved) is shown: never sent hidden
    SetCollapsed(
      "CtlFlagMultipleCollapsableComment",
      $("#CtlFlagMultiplePointsCommentBox").val().trim() === ""
    );
    ShowDialog("CtlFlagPointsRange");
  }

  // Fills the start and end with the time range shown in the plot, to the
  // second: the start rounded down, the end (excluded) one second after the
  // shown end, so that every point shown is flagged. Unzoomed, the shown end is
  // the last point itself: rounding it up would change nothing, and exclude it.
  UseShownRange() {
    var range = this.GetShownRange ? this.GetShownRange() : undefined;
    if (range === undefined) return;
    var start = luxon.DateTime.fromMillis(Math.floor(range.min / 1000) * 1000, { zone: "utc" });
    var end = luxon.DateTime.fromMillis(Math.floor(range.max / 1000) * 1000 + 1000, { zone: "utc" });
    CtlFlagDataRange.SetDayAndTime(this.StartTimePicker, "#CtlFlagRangeStartTime", start);
    CtlFlagDataRange.SetDayAndTime(this.EndTimePicker, "#CtlFlagRangeEndTime", end);
  }

  // Sets a calendar to the UTC day of `dateTime` (a luxon UTC DateTime; the
  // calendar works with local midnights, see UtcDateTime) and its time field
  static SetDayAndTime(picker, timeField, dateTime) {
    // Calls the calendar's onSelect, which sets the day
    picker.setDate(new Date(dateTime.year, dateTime.month - 1, dateTime.day));
    $(timeField).val(dateTime.toFormat("HH:mm:ss"));
  }

  // Warns when the series to flag is not one of the plotted ones
  ShowTargetNote() {
    var note = $("#CtlFlagRangeTargetNote");
    var selected = this.TimeSeriesSelect
      ? this.TimeSeriesSelect.GetSelectedTimeseries()[0]
      : undefined;
    if (selected === undefined || !selected.DatasetId) {
      note.prop("hidden", true);
      return;
    }
    var allSubstances = $("#CtlFlagMultipleAllSubstances").is(":checked");
    var isPlotted = this.LoadedTimeseries.some(function (timeseries) {
      return (
        timeseries.DatasetId == selected.DatasetId &&
        (allSubstances || timeseries.Substance === selected.Substance)
      );
    });
    note
      .text(
        this.LoadedTimeseries.length === 0
          ? "No data is plotted: check that this is the time series to flag."
          : "This time series is not plotted: check that it is the one to flag."
      )
      .prop("hidden", isPlotted);
  }

  // "yyyy-mm-dd" of a day picked in the calendar (a local midnight)
  static DayString(date) {
    var pad = function (number) {
      return String(number).padStart(2, "0");
    };
    return (
      date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate())
    );
  }

  // The picked day (a local midnight from the calendar) at the time "HH:mm" or
  // "HH:mm:ss" UTC, as a Date, or null if the time isn't valid. An empty time
  // gives emptyHours:00 (24 = 00:00 of the next day).
  static UtcDateTime(day, timeText, emptyHours) {
    var date = luxon.DateTime.utc(day.getFullYear(), day.getMonth() + 1, day.getDate());
    var text = timeText.trim();
    if (text === "") {
      return date.plus({ hours: emptyHours }).toJSDate();
    }
    var time = ["H:mm:ss", "H:mm"]
      .map(function (format) {
        return luxon.DateTime.fromFormat(text, format, { zone: "utc" });
      })
      .find(function (parsed) {
        return parsed.isValid;
      });
    // Luxon reads 24:00 as 00:00 of the same day
    if (time === undefined || text.startsWith("24")) {
      return null;
    }
    return date
      .set({ hour: time.hour, minute: time.minute, second: time.second })
      .toJSDate();
  }
}
