// ------------------------------------------------------------------------------
// Holds all the javascript for the ExportData page
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

var timeSeriesSelectInstance = new CtlTimeseriesSelect("#TimeseriesSelect");
var MessageContainer = "#MessageContainer";

// The id of the selected dataset, or undefined (none yet, or no datasets)
function SelectedDatasetId() {
  var selected = timeSeriesSelectInstance.GetSelectedTimeseries()[0];
  return selected && selected.DatasetId ? selected.DatasetId : undefined;
}

// Exports the data for the selected dataset. Before a NAS export, warns about
// missing metadata.
function ExportData() {
  var selectedExportMode = $("input[name=ExportType]:checked").val();
  var datasetId = SelectedDatasetId();
  if (datasetId === undefined) {
    new CtlMessageRenderer(MessageContainer, "error", "Choose a dataset to export.");
    return;
  }

  if (selectedExportMode != "nasaames") {
    DownloadExport("/ExportData/ExportCSV", datasetId);
    return;
  }

  $.ajax({
    url: "/ExportData/NasMissingMetadata?dataset_id=" + encodeURIComponent(datasetId),
    type: "GET",
    dataType: "json",
    success: function (result) {
      if (!result.missing.length) {
        DownloadExport("/ExportData/ExportNASAAMES", datasetId);
        return;
      }
      var list = $("#MissingMetadataList").empty();
      result.missing.forEach(function (field) {
        list.append($("<li>").text(field));
      });
      $("#MissingMetadataEdit").attr(
        "href",
        "/Manage/Metadata?dataset_id=" + encodeURIComponent(datasetId)
      );
      ShowDialog("MissingMetadataDialog");
    },
    error: function (jqXHR) {
      new CtlMessageRenderer(
        MessageContainer,
        "error",
        AjaxErrorMessage(jqXHR, "Could not check the metadata of the dataset")
      );
    },
  });
}

function ExportAnyway() {
  HideDialog("MissingMetadataDialog");
  var datasetId = SelectedDatasetId();
  if (datasetId !== undefined) DownloadExport("/ExportData/ExportNASAAMES", datasetId);
}

function DownloadExport(url, datasetId) {
  var fileName = "";

  CtlLoading.GetInstance().Show();
  fetch(url + "?dataset_id=" + encodeURIComponent(datasetId))
    .then(function (res) {
      if (res.status == 403) {
        throw "You don't have the right to export this dataset.";
      }
      if (res.status != 200) {
        // Errors come as {success: false, message}
        return res.json().then(
          function (body) {
            throw body.message || "Could not export the dataset.";
          },
          function () {
            throw "Could not export the dataset.";
          }
        );
      }
      fileName = GetFileNameFromHttpResponse(res);
      return res.blob();
    })
    .then(function (data) {
      var a = document.createElement("a");
      var objectUrl = window.URL.createObjectURL(data);
      a.href = objectUrl;
      a.download = fileName;
      CtlLoading.GetInstance().Hide();
      a.click();
      // Frees the exported file from memory once the download has started
      // (revoked right away, some browsers cancel the download)
      setTimeout(function () {
        window.URL.revokeObjectURL(objectUrl);
      }, 60000);
    })
    .catch(function (e) {
      new CtlMessageRenderer(MessageContainer, "error", e);
      CtlLoading.GetInstance().Hide();
    });
}
