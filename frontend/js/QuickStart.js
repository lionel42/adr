// ------------------------------------------------------------------------------
// Holds all the javascript for the QuickStart page
// Author: Tino Heuberger
// Copyright: © 2019 Empa
// ------------------------------------------------------------------------------

var messageRenderingContainer = "#MessageContainer";

var timeSeriesSelectInstance = null;
var CtlChangeDefaultReferenceDataset;
// The dataset compared with (a dataset of GetDatasets)
var ReferenceDataset;

$(function () {
  // The last selection, as "<datasetId>@<substance>" (older versions added a ";")
  var saved = String(StoredValue(QUICK_START_SELECTION_STORAGE_KEY, "")).replace(/;$/, "");
  var timeSeriesToPreselect = saved
    ? [CtlTimeseriesSelect.ParsePreselection(saved)]
    : undefined;

  timeSeriesSelectInstance = new CtlTimeseriesSelect(
    "#TimeseriesSelect",
    function () {
      var selected = timeSeriesSelectInstance.GetSelectedTimeseries()[0];
      StoreValue(
        QUICK_START_SELECTION_STORAGE_KEY,
        selected.DatasetId + "@" + selected.Substance
      );
      LoadQuickStartEntries();
    },
    timeSeriesToPreselect
  );

  LoadQuickStartEntries();
  LoadDefaultReferenceDataset();
});

async function LoadDefaultReferenceDataset() {
  var data = await CtlDatasetsRepository.GetDatasets();
  if (data.length === 0) return;

  // The saved one (its id, as text), else the first dataset
  var savedId = String(StoredValue(QUICK_START_REFERENCE_STORAGE_KEY, ""));
  ReferenceDataset =
    data.find(function (dataset) {
      return String(dataset.id) === savedId;
    }) || data[0];

  $("#LblReferenceStation").text(ReferenceDataset.station);
  DisplayReferenceStation();
}

function DisplayReferenceStation() {
  CtlChangeDefaultReferenceDataset = new CtlChangeSelectedTimeseries(
    "#SelectNewDefaultDataset",
    ReferenceDataset.id,
    function (newDataset) {
      $("#LblReferenceStation").text(newDataset[0].station);

      StoreValue(QUICK_START_REFERENCE_STORAGE_KEY, String(newDataset[0].id));

      ReferenceDataset = newDataset[0];
      LoadQuickStartEntries();
    }
  );
}

function OpenChangeSelectedDatasetDialog() {
  if (ReferenceDataset === undefined) ReferenceNotLoaded();
  else CtlChangeDefaultReferenceDataset.Show();
}

// Until the datasets are loaded (or if loading them failed), there is no
// reference to compare with
function ReferenceNotLoaded() {
  new CtlMessageRenderer(
    messageRenderingContainer,
    "error",
    "The reference station isn't loaded yet: try again in a moment, or reload the page."
  );
}

// Number of the latest quick start request: a slower reply for an earlier
// selection is ignored
var quickStartRequest = 0;

function LoadQuickStartEntries() {
  var selectedDataset = timeSeriesSelectInstance.GetSelectedTimeseries()[0];
  if (selectedDataset === undefined || selectedDataset == null) return;

  var request = ++quickStartRequest;
  return $.ajax({
    url: "/QuickStart/GetQuickStartEntries",
    data: { dataset_id: selectedDataset.DatasetId },
    type: "GET",
    success: function (result) {
      if (request === quickStartRequest) RenderQuickStartEntries(result);
    },
    error: function (jqXHR, textStatus, errorThrown) {
      if (request !== quickStartRequest) return;
      new CtlMessageRenderer(
        messageRenderingContainer,
        "error",
        "Could not load the quick start data."
      );
    },
  });
}

// Substance names come from imported files, so they are set as text and
// passed to the click handler directly instead of through HTML attributes.
function RenderQuickStartEntries(entries) {
  var container = $("#QuickStartEntries").empty();
  var row;
  entries.forEach(function (entry, i) {
    if (i % 5 == 0) {
      row = $("<div class='row'>");
      container.append(row);
    }
    var box = $("<div class='col-md-2 box'>").append(
      $("<a>").append(
        $("<div class='content'>").append(
          document.createTextNode(entry.substance1),
          "<br />",
          $("<a>").text("vs"),
          "<br />",
          document.createTextNode(entry.substance2)
        )
      )
    );
    box.on("click", function () {
      OpenQuickStartLink(entry.substance1, entry.substance2);
    });
    row.append(box);
  });
}

function OpenQuickStartLink(substance1, substance2) {
  if (ReferenceDataset === undefined) {
    ReferenceNotLoaded();
    return;
  }
  var selectedTimeseries = timeSeriesSelectInstance.GetSelectedTimeseries();
  var url =
    "/QATool?preselectDatasets=" +
    selectedTimeseries[0].DatasetId +
    "@" +
    encodeURIComponent(substance1) +
    ";" +
    selectedTimeseries[0].DatasetId +
    "@" +
    encodeURIComponent(substance2) +
    "&" +
    "ReferenceDataSet=" +
    ReferenceDataset.id;
  document.location = url;
}
