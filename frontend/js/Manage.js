// ------------------------------------------------------------------------------
// Holds all the javascript for the Manage Datasets page
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

$(function () {
  // Setup the controls
  timeseriesSelect = new CtlTimeseriesSelect(
    "#TimeseriesSelect",
    OnTimeseriesSelectionChanged
  );
});

// Container in which we will display messages
var messageContainer = "#MessageContainer";
var timeseriesSelect = undefined;
var currentDatasetInfo = undefined;

function OnTimeseriesSelectionChanged() {
  // Until the new dataset's details arrive, nothing is shown and the buttons are
  // disabled, so they can't act on the previous dataset
  currentDatasetInfo = undefined;
  RenderDatasetInfo(undefined);

  var selectedDataset = timeseriesSelect.GetSelectedTimeseries()[0];
  if (!selectedDataset || !selectedDataset.DatasetId) return;
  var datasetId = selectedDataset.DatasetId;

  $.ajax({
    url: "/QATool/GetDatasetInfo?dataset_id=" + encodeURIComponent(datasetId),
    type: "GET",
    dataType: "json",
    success: function (result) {
      if (!IsSelectedDataset(datasetId)) return;
      currentDatasetInfo = result;
      RenderDatasetInfo(result);
    },
    error: function (jqXHR) {
      if (!IsSelectedDataset(datasetId)) return;
      new CtlMessageRenderer(
        messageContainer,
        "error",
        AjaxErrorMessage(jqXHR, "Could not load the details of the dataset.")
      );
    },
  });
}

// Whether the dataset is still the selected one (else its reply is ignored)
function IsSelectedDataset(datasetId) {
  var selected = timeseriesSelect.GetSelectedTimeseries()[0];
  return selected !== undefined && selected.DatasetId == datasetId;
}

function RenderDatasetInfo(datasetInfo) {
  var panel = $("#DatasetInfoPanel .card-body");

  if (!datasetInfo) {
    panel.html("<p>Select a dataset to see its details.</p>");
    $(".btnLockDataset, .btnDatasetMetadata, .btnDeleteDataset").prop("disabled", true);
    $("#DatasetAccessNote").hide();
    return;
  }

  var lockedBadge = datasetInfo.locked
    ? $("<span class='badge bg-danger'>").text("Locked")
    : $("<span class='badge bg-success'>").text("Unlocked");

  // Values come from the server (e.g. the imported file name), so set as text
  var list = $("<dl>");
  var addEntry = function (label, value) {
    list.append($("<dt>").text(label), $("<dd>").append(value));
  };
  addEntry("Name", document.createTextNode(datasetInfo.name));
  addEntry("Station", document.createTextNode(datasetInfo.station));
  addEntry(
    "Start date",
    document.createTextNode(FormatDateTime(datasetInfo.startDate))
  );
  addEntry(
    "Revision",
    document.createTextNode(FormatDateTime(datasetInfo.revision))
  );
  if (datasetInfo.creationDate) {
    addEntry(
      "Imported on",
      document.createTextNode(
        FormatDateTime(datasetInfo.creationDate)
      )
    );
  }
  addEntry("Status", lockedBadge);
  var rightNames = { qa: "QA", import: "Import", flag: "Flag", delete: "Delete" };
  addEntry(
    "Your rights on " + datasetInfo.station,
    document.createTextNode(
      datasetInfo.rights
        .map(function (right) {
          return rightNames[right];
        })
        .join(", ")
    )
  );

  panel.empty().append(list);

  // Lock and delete need the Delete right on the dataset's station
  var canDelete = datasetInfo.rights.indexOf("delete") >= 0;
  $(".btnDatasetMetadata").prop("disabled", false);
  // A locked dataset must be unlocked before it can be deleted
  $(".btnDeleteDataset").prop("disabled", !canDelete || datasetInfo.locked);
  $(".btnLockDataset")
    .prop("disabled", !canDelete)
    .text(datasetInfo.locked ? "Unlock dataset" : "Lock dataset");

  var notes = [];
  if (!canDelete) {
    notes.push("Locking and deleting this dataset needs the Delete right on station " + datasetInfo.station + ".");
  } else if (datasetInfo.locked) {
    notes.push("Unlock this dataset to delete it.");
  }
  if (datasetInfo.rights.indexOf("import") < 0) {
    notes.push("Its metadata is read-only for you: editing needs the Import right.");
  }
  $("#DatasetAccessNote")
    .toggle(notes.length > 0)
    .empty()
    .append($("<i class='bi bi-lock-fill'>"), " ", document.createTextNode(notes.join(" ") + " " + ContactAdminText()));
}

function OpenDatasetMetadata() {
  if (!currentDatasetInfo) return;
  window.location =
    "/Manage/Metadata?dataset_id=" + encodeURIComponent(currentDatasetInfo.id);
}

function ToggleDatasetLock() {
  // The dataset shown now (another one may be selected before the reply)
  var dataset = currentDatasetInfo;
  if (!dataset) return;

  var newLockedState = !dataset.locked;

  $.ajax({
    url: "/Manage/SetDatasetLocked",
    type: "POST",
    data: { dataset_id: dataset.id, locked: newLockedState },
    success: function (result) {
      new CtlMessageRenderer(messageContainer, "success", result.message);
      dataset.locked = newLockedState;
      if (dataset === currentDatasetInfo) RenderDatasetInfo(dataset);
    },
    error: function (jqXHR) {
      new CtlMessageRenderer(
        messageContainer,
        "error",
        AjaxErrorMessage(
          jqXHR,
          "Could not lock or unlock the dataset."
        )
      );
    },
  });
}

function DeleteDatasetConfirm() {
  var selectedDataset = timeseriesSelect.GetSelectedTimeseries()[0];
  ConfirmDialog({
    title: "Delete dataset",
    message:
      "You are about to delete the dataset " +
      selectedDataset.Name +
      ", with its flags and comments. This can't be undone, and can take a minute or two.",
    confirmText: "Delete",
  }).then(function (confirmed) {
    if (confirmed) DeleteDataset();
  });
}

function DeleteDataset() {
  var selectedDataset = timeseriesSelect.GetSelectedTimeseries()[0];

  $.ajax({
    url:
      "/Manage/DeleteDataset?dataset_id=" +
      encodeURIComponent(selectedDataset.DatasetId),
    type: "DELETE",
    success: function (result) {
      new CtlMessageRenderer(
        messageContainer,
        "success",
        "Dataset deleted."
      );

      // The cached dataset list still has the deleted dataset
      CtlDatasetsRepository.Invalidate();
      $("#TimeseriesSelect").html("");
      timeseriesSelect = new CtlTimeseriesSelect(
        "#TimeseriesSelect",
        OnTimeseriesSelectionChanged
      );
    },
    error: function (jqXHR, textStatus, errorThrown) {
      new CtlMessageRenderer(
        messageContainer,
        "error",
        AjaxErrorMessage(jqXHR, "Could not delete the dataset.")
      );
    },
  });
}
