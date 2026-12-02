// ------------------------------------------------------------------------------
// This control allows to select several timeseries
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

// Variable plotted when none is chosen (see VARIABLE_LABELS in dataset_storage.py)
const DEFAULT_VARIABLE = "conc";

class CtlTimeseriesSelect extends BaseControl {
  Colors = ["#ff8080", "#80FF80", "#8080FF", "#ffb680", "#FF80FF", "#80FFFF"];
  Datasets = [];
  // Dataset id -> request of its variables per substance (GetVariablesForDataset)
  VariablesByDataset = {};
  // Number of rows loading their substances (see Changed)
  PendingRequests = 0;

  // timeseriesToPreselect: objects from CtlTimeseriesSelect.ParsePreselection.
  // showVariables: add a column to choose the variable of each row (e.g. the
  // concentration or the peak area); without, rows are concentrations.
  // editableRows: each row can be removed (× button) and moved (drag its number).
  //
  // The rows are read in their order on the page (first row = time series 1); each
  // row's selects are found inside the row, so a row can move or be removed while
  // its requests are pending.
  constructor(
    container,
    onSelectedChangeCallback,
    timeseriesToPreselect,
    onDatasetToPreselectSelected,
    showVariables = false,
    editableRows = false
  ) {
    super(container);

    this.OnSelectedChangeCallback = onSelectedChangeCallback;
    this.OnDatasetToPreselectSelected = onDatasetToPreselectSelected;
    this.ShowVariables = showVariables;
    this.EditableRows = editableRows;

    this.html =
      "<tr><td class='timeseriesNr'>#</td><td class='lockIndicator'></td>" +
      "<td>Station</td><td>Dataset</td><td class='revisionSelect'>Revision</td>" +
      "<td class='substanceSelect'>Substance</td>" +
      (showVariables ? "<td class='variableSelect'>Variable</td>" : "") +
      "<td class='colorSelect'>Color</td>" +
      (editableRows ? "<td></td>" : "") +
      "</tr>";
    this.InjectHtml();
    this.LoadDatasets(
      function () {
        // A preselected dataset may no longer exist (e.g. an old link or cookie):
        // it is left out with a warning, and nothing is loaded automatically
        var preselections = (timeseriesToPreselect || []).filter(
          function (preselection) {
            if (this.GetDatasetToPreselect(preselection).dataset) return true;
            this.PreselectionNotFound("dataset " + preselection.datasetId);
            return false;
          }.bind(this)
        );
        if (preselections.length > 0) {
          preselections.forEach(
            function (preselection) {
              this.AddRow(preselection);
            }.bind(this)
          );
        } else {
          // Add a first row
          this.AddRow();
        }
      }.bind(this)
    );
  }

  // Parses "<datasetId>@<substance>" (a reference dataset as "R<datasetId>@...";
  // the substance may itself contain "@") into a preselection object.
  static ParsePreselection(text, variable) {
    var separator = text.indexOf("@");
    var datasetId = separator < 0 ? text : text.substring(0, separator);
    var isReference = datasetId.startsWith("R");
    return {
      datasetId: isReference ? datasetId.substring(1) : datasetId,
      substance: separator < 0 ? undefined : text.substring(separator + 1),
      variable: variable || undefined,
      isReference: isReference,
    };
  }

  async LoadDatasets(callback) {
    var data = await CtlDatasetsRepository.GetDatasets();
    this.Datasets = data;

    // Without any datasets there is nothing to select, so don't add a row
    // (which would otherwise trigger requests with a null dataset_id).
    // CtlDatasetsRepository already shows a warning in this case.
    if (data.length === 0) return;

    if (callback !== undefined) callback();
  }

  // Warns that a preselected time series (`what`, e.g. "dataset 12") was not
  // found, and stops the automatic load: the rows no longer show what was asked
  PreselectionNotFound(what) {
    this.OnDatasetToPreselectSelected = undefined;
    new CtlMessageRenderer(
      "#MessageContainer",
      "warning",
      "The previously selected " + what + " no longer exists: check the selected time series."
    );
  }

  // The rows of the time series, in order
  Rows() {
    return $(this.Container + " tr.timeseriesRow");
  }

  // The value of a select of a row ("" if there is no such row)
  RowValue(row, selectClass) {
    return row.find("select." + selectClass).val() || "";
  }

  // Reports a change of the selection, unless rows are still loading their
  // substances: the last one to finish reports it
  Changed() {
    if (this.PendingRequests > 0) return;
    if (this.OnSelectedChangeCallback !== undefined) this.OnSelectedChangeCallback();
  }

  // Shows each row's number (its position) and allows removing a row only when
  // there are several
  RenumberRows() {
    var rows = this.Rows();
    rows.each(function (index) {
      $(this)
        .find(".timeseriesNr")
        .text("#" + (index + 1));
    });
    rows.find(".timeseriesRemove").prop("disabled", rows.length <= 1);
  }

  RemoveRow(row) {
    if (this.Rows().length <= 1) return;
    row.remove();
    this.RenumberRows();
    this.Changed();
  }

  // datasetToPreselect: a preselection object (see ParsePreselection)
  // copySubstanceFromTwoRowsAgo (the "Add" button): the new row takes the substance
  // of the row two rows above if true (scatter plot pairs), of the row above if
  // false; undefined: no copy
  AddRow(datasetToPreselect, copySubstanceFromTwoRowsAgo) {
    var rows = this.Rows();
    var count = rows.length;
    var rowToCopy =
      copySubstanceFromTwoRowsAgo === undefined
        ? -1
        : count - (copySubstanceFromTwoRowsAgo ? 2 : 1);
    // (not rows.eq of a negative index: jQuery counts it from the end)
    var substanceToCopy =
      rowToCopy >= 0 ? this.RowValue(rows.eq(rowToCopy), "substanceSelect") : undefined;
    var parentStation = count > 0 ? this.RowValue(rows.last(), "stationSelect") : "";

    var stationOptions = [];
    var addedItems = [];
    var isReferenceStation = false;
    var materialized =
      datasetToPreselect !== undefined ? this.GetDatasetToPreselect(datasetToPreselect) : {};
    for (var i = 0; i < this.Datasets.length; i++) {
      var selected = false;

      if (
        materialized.dataset &&
        this.Datasets[i].station === materialized.dataset.station
      ) {
        selected = true;
        isReferenceStation = materialized.referenceStation;
      } else if (parentStation !== "" && datasetToPreselect === undefined) {
        if (parentStation == this.Datasets[i].station) {
          selected = true;
        }
      } else if (i === 0) selected = true;

      if (!ArrayContainsItem(addedItems, this.Datasets[i].station)) {
        stationOptions.push(
          this.MakeOption(
            this.Datasets[i].station,
            this.Datasets[i].station,
            selected
          )
        );
        addedItems.push(this.Datasets[i].station);
      }
    }

    // The first color no row uses (rows can be removed and moved, so not by count)
    var usedColors = rows
      .find("input.colorSelect")
      .map(function () {
        return $(this).val().toLowerCase();
      })
      .get();
    var color =
      this.Colors.find(function (candidate) {
        return !usedColors.includes(candidate.toLowerCase());
      }) || this.Colors[count % this.Colors.length];
    if (isReferenceStation) {
      color = "#AAAAAA";
    }

    var row = $("<tr class='timeseriesRow'>").append(
      $("<td class='timeseriesNr'>"),
      $("<td class='lockIndicator'>"),
      $("<td>").append($("<select class='stationSelect'>").append(stationOptions)),
      $("<td>").append($("<select class='datasetSelect'>")),
      $("<td>").append($("<select class='revisionSelect'>")),
      $("<td>").append($("<select class='substanceSelect'>")),
      this.ShowVariables ? $("<td>").append($("<select class='variableSelect'>")) : null,
      $("<td>").append($("<input type='color' class='colorSelect'>").val(color))
    );
    if (this.EditableRows) {
      row.append(
        $("<td>").append(
          $(
            "<button type='button' class='btn btn-sm btn-link timeseriesRemove' " +
              "title='Remove this time series'><i class='bi bi-x-lg'></i></button>"
          ).on("click", this.RemoveRow.bind(this, row))
        )
      );
      this.MakeDraggable(row);
    }
    $(this.Container).append(row);
    this.RenumberRows();

    row.find("select.stationSelect").on("change", this.OnStationSelectChanged.bind(this, row));
    row.find("select.datasetSelect").on("change", this.OnDataSetSelectChanged.bind(this, row));
    row.find("select.revisionSelect").on("change", this.OnRevisionSelectChanged.bind(this, row));
    row.find("select.substanceSelect").on("change", this.OnSubstanceSelectChanged.bind(this, row));
    row.find("select.variableSelect").on("change", this.Changed.bind(this));

    // Fill the next selects of the row (calls Changed once its substances are loaded)
    this.OnStationSelectChanged(row, undefined, datasetToPreselect, substanceToCopy);
  }

  // Rows move by dragging their number, dropped before or after another row
  MakeDraggable(row) {
    var handle = row
      .find(".timeseriesNr")
      .attr("draggable", "true")
      .addClass("timeseriesDragHandle")
      .attr("title", "Drag to move this time series");
    var clearMarks = function () {
      this.Rows().removeClass("dropBefore dropAfter");
    }.bind(this);

    handle.on("dragstart", function (e) {
      CtlTimeseriesSelect.Dragged = row;
      var transfer = e.originalEvent.dataTransfer;
      transfer.effectAllowed = "move";
      // Needed by Firefox to start dragging
      transfer.setData("text/plain", "");
      transfer.setDragImage(row.get(0), 0, 0);
      row.addClass("dragging");
    });
    handle.on("dragend", function () {
      row.removeClass("dragging");
      CtlTimeseriesSelect.Dragged = undefined;
      clearMarks();
    });

    // Whether a drop at the mouse goes before the row (upper half) or after it
    var before = function (e) {
      var box = row.get(0).getBoundingClientRect();
      return e.originalEvent.clientY < box.top + box.height / 2;
    };
    row.on("dragover", function (e) {
      var dragged = CtlTimeseriesSelect.Dragged;
      if (!dragged || dragged.closest("table").get(0) !== row.closest("table").get(0))
        return;
      e.preventDefault();
      clearMarks();
      if (dragged.get(0) !== row.get(0))
        row.addClass(before(e) ? "dropBefore" : "dropAfter");
    });
    row.on(
      "drop",
      function (e) {
        var dragged = CtlTimeseriesSelect.Dragged;
        if (!dragged || dragged.get(0) === row.get(0)) return;
        e.preventDefault();
        if (before(e)) row.before(dragged);
        else row.after(dragged);
        clearMarks();
        this.RenumberRows();
        this.Changed();
      }.bind(this)
    );
  }

  OnStationSelectChanged(row, e, datasetToPreselect, substanceToCopy) {
    var dataSetOptions = [];
    var station = this.RowValue(row, "stationSelect");
    var alreadyAddedDates = [];

    // The preselected dataset may no longer exist on the server (e.g. stale cookie)
    var preselectedDataset = datasetToPreselect
      ? this.GetDatasetToPreselect(datasetToPreselect).dataset
      : undefined;
    // The start date to select: the preselected one, else the one of the row
    // above (a new row), else none (the first one is shown). Only one: with both,
    // the later option would win (e.g. two revisions of a station preselected).
    var wanted = preselectedDataset
      ? preselectedDataset.startDate
      : this.RowValue(row.prev("tr.timeseriesRow"), "datasetSelect");

    // Fill up dataset select
    for (var i = 0; i < this.Datasets.length; i++) {
      if (this.Datasets[i].station === station) {
        var startDate = this.Datasets[i].startDate;
        if (!ArrayContainsItem(alreadyAddedDates, startDate)) {
          dataSetOptions.push(
            this.MakeOption(startDate, FormatDate(new Date(startDate)), startDate == wanted)
          );
          alreadyAddedDates.push(startDate);
        }
      }
    }

    row.find("select.datasetSelect").empty().append(dataSetOptions);

    this.OnDataSetSelectChanged(row, undefined, datasetToPreselect, substanceToCopy);
  }
  OnDataSetSelectChanged(row, e, datasetToPreselect, substanceToCopy) {
    var options = [];
    var station = this.RowValue(row, "stationSelect");
    var dataset = this.RowValue(row, "datasetSelect");

    var preselectedDataset =
      datasetToPreselect !== undefined
        ? this.GetDatasetToPreselect(datasetToPreselect).dataset
        : undefined;
    // The revision to select: the preselected one, else the one of the row above
    // (a new row), else none (the first one is shown). Only one (see above).
    var wanted = preselectedDataset
      ? preselectedDataset.id
      : this.RowValue(row.prev("tr.timeseriesRow"), "revisionSelect");

    for (var i = 0; i < this.Datasets.length; i++) {
      if (
        this.Datasets[i].station === station &&
        this.Datasets[i].startDate === dataset
      ) {
        var id = this.Datasets[i].id;
        options.push(
          this.MakeOption(id, FormatDate(new Date(this.Datasets[i].revision)), id == wanted)
        );
      }
    }

    row.find("select.revisionSelect").empty().append(options);

    // (calls Changed once the substances are loaded)
    this.OnRevisionSelectChanged(row, undefined, datasetToPreselect, substanceToCopy);
  }
  OnRevisionSelectChanged(row, e, datasetToPreselect, substanceToCopy) {
    var previousSelection = this.RowValue(row, "substanceSelect");

    this.UpdateLockIndicator(row);

    // Changed is not reported while a row is loading (its substance is not known)
    this.PendingRequests++;
    var requestedRevision = this.RowValue(row, "revisionSelect");
    $.ajax({
      url: "/QATool/GetSubstancesForDataset",
      data: { dataset_id: requestedRevision },
      type: "GET",
      dataType: "json",
      success: function (result) {
        // The row's revision changed meanwhile: a later request fills the row
        if (this.RowValue(row, "revisionSelect") !== requestedRevision) {
          this.PendingRequests--;
          this.Changed();
          return;
        }
        // Keep the substance of the row (or the preselected or copied one).
        // Names are case-sensitive: CO and Co are different substances.
        var wanted = [
          previousSelection,
          datasetToPreselect ? datasetToPreselect.substance : undefined,
          substanceToCopy,
        ];
        var options = result.map((substance) =>
          this.MakeOption(substance, substance, wanted.includes(substance))
        );
        row.find("select.substanceSelect").empty().append(options);

        var preselectedSubstance = datasetToPreselect ? datasetToPreselect.substance : undefined;
        if (preselectedSubstance !== undefined && !result.includes(preselectedSubstance))
          this.PreselectionNotFound("substance " + preselectedSubstance);

        var preselectedVariable = datasetToPreselect ? datasetToPreselect.variable : undefined;
        this.FillVariables(row, preselectedVariable)
          .done(
            function (filled) {
              if (
                filled &&
                preselectedVariable !== undefined &&
                this.RowValue(row, "variableSelect") !== preselectedVariable
              )
                this.PreselectionNotFound("variable " + preselectedVariable);
            }.bind(this)
          )
          .always(
            function () {
              this.PendingRequests--;
              this.Changed();
              if (datasetToPreselect && this.OnDatasetToPreselectSelected) {
                this.OnDatasetToPreselectSelected();
              }
            }.bind(this)
          );
      }.bind(this),
      error: function (jqXHR) {
        // Not reported as changed: the row has no valid substance
        this.PendingRequests--;
        var message =
          jqXHR.status === 401
            ? "Your session has expired: sign in again."
            : "Could not load the substances of the dataset.";

        new CtlMessageRenderer("#MessageContainer", "error", message);
      }.bind(this),
    });
  }
  // Station and substance names come from imported files, so options are
  // built as elements. Like with parsed HTML, the last selected option wins.
  MakeOption(value, text, selected) {
    var option = $("<option>").val(value).text(text);
    if (selected) option.attr("selected", "selected");
    return option;
  }
  OnSubstanceSelectChanged(row) {
    this.FillVariables(row).always(this.Changed.bind(this));
  }

  // The variables of a dataset per substance ({substance: [{name, label}]}),
  // requested once per dataset. A failed request is forgotten, so the next row
  // of that dataset asks again.
  GetVariables(datasetId) {
    if (!(datasetId in this.VariablesByDataset)) {
      var request = $.ajax({
        url: "/QATool/GetVariablesForDataset",
        data: { dataset_id: datasetId },
        type: "GET",
        dataType: "json",
      });
      this.VariablesByDataset[datasetId] = request;
      request.fail(
        function () {
          if (this.VariablesByDataset[datasetId] === request)
            delete this.VariablesByDataset[datasetId];
        }.bind(this)
      );
    }
    return this.VariablesByDataset[datasetId];
  }

  // Fills the variable select of a row with the variables of its substance,
  // keeping `preferred` (or the current choice) if the substance has it, else the
  // first one (the concentration when there is one). Returns a promise of
  // whether it filled the select.
  FillVariables(row, preferred) {
    if (!this.ShowVariables) return $.Deferred().resolve(false).promise();

    var select = row.find("select.variableSelect");
    var keep = preferred || select.val() || DEFAULT_VARIABLE;
    var datasetId = this.RowValue(row, "revisionSelect");
    var substance = this.RowValue(row, "substanceSelect");

    return this.GetVariables(datasetId).then(
      function (variables) {
        // The row changed meanwhile: the call for its new choice fills it
        if (!this.RowShows(row, datasetId, substance)) return false;
        var list = variables[substance] || [];
        var available = list.some(function (variable) {
          return variable.name === keep;
        });
        select.empty().append(
          list.map(
            function (variable, index) {
              var selected = available ? variable.name === keep : index === 0;
              return this.MakeOption(variable.name, variable.label, selected);
            }.bind(this)
          )
        );
        return true;
      }.bind(this)
    );
  }
  // Whether the row still has this dataset and substance selected
  RowShows(row, datasetId, substance) {
    return (
      this.RowValue(row, "revisionSelect") === datasetId &&
      this.RowValue(row, "substanceSelect") === substance
    );
  }
  UpdateLockIndicator(row) {
    var datasetId = this.RowValue(row, "revisionSelect");
    var dataset = undefined;
    for (var i = 0; i < this.Datasets.length; i++) {
      if (this.Datasets[i].id == datasetId) {
        dataset = this.Datasets[i];
        break;
      }
    }

    row.find(".lockIndicator").html(
      dataset && dataset.locked
        ? "<i class='bi bi-lock-fill lockIcon' title='This dataset is locked for editing'></i>"
        : ""
    );
  }
  GetTimeseriesCount() {
    return this.Rows().length;
  }
  // The time series of the rows, in their order on the page
  GetSelectedTimeseries() {
    var selected = [];
    var datasets = this.Datasets;

    this.Rows().each(function () {
      var id = $(this).find("select.revisionSelect").val();
      var serverDataset = undefined;

      // Search the name of the dataseries
      for (var i = 0; i < datasets.length; i++) {
        if (datasets[i].id == id) {
          serverDataset = datasets[i];
          break;
        }
      }
      var timeseries = {};
      timeseries.DatasetId = id;
      timeseries.id = id;
      timeseries.Substance = $(this).find("select.substanceSelect").val();
      // Without the variable column, rows are concentrations
      var variableSelect = $(this).find("select.variableSelect");
      timeseries.Variable = variableSelect.val() || DEFAULT_VARIABLE;
      timeseries.VariableLabel =
        variableSelect.find("option:selected").text() || "Concentration";
      timeseries.Color = $(this).find("input.colorSelect").val();

      if (serverDataset !== undefined) {
        timeseries.Name = serverDataset.name;
        timeseries.Station = serverDataset.station;
        timeseries.Revision = serverDataset.revision;
        timeseries.Startdate = serverDataset.startDate;
      }

      // TODO: Clean up upper / lower case
      timeseries.id = id;
      timeseries.substance = timeseries.Substance;
      timeseries.name = timeseries.Name;
      timeseries.station = timeseries.Station;

      selected.push(timeseries);
    });

    return selected;
  }
  // The dataset of a preselection object (undefined if it no longer exists on
  // the server, e.g. a stale cookie), with its substance and reference flag
  GetDatasetToPreselect(preselection) {
    var dataset = this.Datasets.find(function (candidate) {
      return candidate.id == preselection.datasetId;
    });
    return {
      dataset: dataset,
      substance: preselection.substance,
      referenceStation: preselection.isReference,
    };
  }
}
