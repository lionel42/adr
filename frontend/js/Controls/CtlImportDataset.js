// ------------------------------------------------------------------------------
// Base control for importing a dataset file into the QATool. Handles checking
// whether the chosen file matches an existing dataset (station + start date +
// revision, parsed out of the file name) and reflecting that on the upload
// button/warning, plus the actual upload. Subclasses (CSV, NAS, ...) only need
// to provide the file-name parsing rule and the upload endpoint details.
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------
class CtlImportDataset {
  constructor(container, messageContainer) {
    this.Container = container;
    this.MessageContainer = messageContainer;

    // Unique per instance so several import controls (e.g. CSV and NAS tabs)
    // can be injected into the same page without id collisions.
    var uniqueId = Guid();
    this.FileInputId = "CtlImportFileUpload_" + uniqueId;
    this.ButtonId = "BtnImport_" + uniqueId;
    this.WarningId = "DatasetImportWarning_" + uniqueId;
    this.ErrorId = "DatasetImportError_" + uniqueId;
  }

  // ----- To be implemented by subclasses -----

  GetFileAccept() {
    throw new Error("GetFileAccept must be implemented by subclass");
  }

  GetUploadUrl() {
    throw new Error("GetUploadUrl must be implemented by subclass");
  }

  GetFileFieldName() {
    throw new Error("GetFileFieldName must be implemented by subclass");
  }

  // Returns { station, startDate, revisionDate } (dates as "YYYY-MM-DD"),
  // or null if fileName doesn't match the expected naming convention.
  ParseFileName(fileName) {
    throw new Error("ParseFileName must be implemented by subclass");
  }

  GetInvalidFileNameMessage() {
    throw new Error("GetInvalidFileNameMessage must be implemented by subclass");
  }

  GetImportErrorMessage() {
    throw new Error("GetImportErrorMessage must be implemented by subclass");
  }

  // Returns the modal/panel body html (everything above the upload
  // button/warning footer), typically ending with this.GetFileInputHtml().
  GetModalBody() {
    throw new Error("GetModalBody must be implemented by subclass");
  }

  // Override to append extra form fields the upload endpoint needs.
  AppendExtraFormData(formData) {}

  // ----- Shared behaviour -----

  // Builds the body+footer html, appends it into Container, and wires up the
  // change/click handlers.
  Inject() {
    $(this.Container).append(this.GetModalBody() + this.GetFooterHtml());
    this.InjectEvents();
  }

  GetFileInputHtml() {
    return (
      '<input type="file" accept="' +
      this.GetFileAccept() +
      '" class="form-control uploadFile" id="' +
      this.FileInputId +
      '" />'
    );
  }

  GetFooterHtml() {
    return (
      '<p id="' +
      this.WarningId +
      '" class="text-warning w-100" style="display:none;"></p>' +
      '<p id="' +
      this.ErrorId +
      '" class="text-danger w-100" style="display:none;"></p>' +
      '<button type="button" id="' +
      this.ButtonId +
      '" class="btn btn-secondary" disabled>Upload</button>'
    );
  }

  InjectEvents() {
    $(this.Container).on(
      "click",
      "#" + this.ButtonId,
      function () {
        this.ImportData();
      }.bind(this)
    );

    $(this.Container).on(
      "change",
      "#" + this.FileInputId,
      function (e) {
        this.OnFileSelected(e);
      }.bind(this)
    );
  }

  async OnFileSelected(e) {
    var fileName = e.target.files.length > 0 ? e.target.files[0].name : "";

    if (fileName === "") {
      this.SetUploadState("none");
      return;
    }

    var parsed = this.ParseFileName(fileName);
    if (!parsed) {
      this.SetUploadState("wrong-file-name");
      return;
    }

    var datasets = (await CtlDatasetsRepository.GetDatasets()) || [];
    var station = CtlImportDataset.FindStation(datasets, parsed.station);
    var existing = datasets.find(function (d) {
      return (
        d.station === station &&
        CtlImportDataset.IsSameDate(d.startDate, parsed.startDate) &&
        CtlImportDataset.IsSameDate(d.revision, parsed.revisionDate)
      );
    });

    this.SetUploadState(existing ? "update" : "new");
  }

  // state: "none" (no/invalid file), "new", "update" or "wrong-file-name"
  SetUploadState(state) {
    var button = $("#" + this.ButtonId);
    var error = $("#" + this.ErrorId);
    var warning = $("#" + this.WarningId);

    var text = "Upload";
    var buttonClass = "btn-secondary";
    var buttonDisabled = true;

    error.hide();
    warning.hide();

    if (state === "update") {
      text = "Update existing dataset";
      buttonClass = "btn-warning";
      buttonDisabled = false;
      warning
        .text(
          "This will update all existing values. Flags and comments already on the QATool will be kept. " +
            "If you want to remove the flags and comments, delete the dataset first."
        )
        .show();
    } else if (state === "new") {
      buttonClass = "btn-success";
      buttonDisabled = false;
    } else if (state === "wrong-file-name") {
      error.text(this.GetInvalidFileNameMessage()).show();
    }

    button
      .removeClass("btn-secondary btn-success btn-warning")
      .addClass(buttonClass)
      .prop("disabled", buttonDisabled)
      .text(text);
  }

  ImportData() {
    var fileInput = $("#" + this.FileInputId)[0];
    if (fileInput.files.length === 0) {
      new CtlMessageRenderer(
        this.MessageContainer,
        "error",
        "Select a file to import."
      );
      return;
    }

    var formData = new FormData();
    formData.append(this.GetFileFieldName(), fileInput.files[0]);
    this.AppendExtraFormData(formData);

    // Disabled while uploading (no double upload); after a successful one it stays
    // disabled until another file is chosen
    var button = $("#" + this.ButtonId).prop("disabled", true);
    $.ajax({
      url: this.GetUploadUrl(),
      type: "POST",
      data: formData,
      processData: false, // tell jQuery not to process the data
      contentType: false, // tell jQuery not to set contentType
      success: function (result) {
        if (result.success) {
          CtlDatasetsRepository.Invalidate();
          this.SetUploadState("none");

          new CtlMessageRenderer(
            this.MessageContainer,
            "success",
            "Dataset imported."
          );
        } else {
          button.prop("disabled", false);
          new CtlMessageRenderer(this.MessageContainer, "error", result.message);
        }
      }.bind(this),
      error: function (xhr) {
        button.prop("disabled", false);
        new CtlMessageRenderer(
          this.MessageContainer,
          "error",
          AjaxErrorMessage(xhr, this.GetImportErrorMessage())
        );
      }.bind(this),
    });
  }

  // Parses a "YYYYMMDD" (or a longer "YYYYMMDD..." timestamp) date part into
  // "YYYY-MM-DD", or null if it doesn't start with 8 digits.
  static ParseFileNameDate(value) {
    if (!/^\d{8}/.test(value)) return null;
    return (
      value.substring(0, 4) + "-" + value.substring(4, 6) + "-" + value.substring(6, 8)
    );
  }

  // The station of the datasets the import goes to, as the server finds it
  // (find_station): the same code, else the same whatever its case (the first in
  // order). undefined if none.
  static FindStation(datasets, code) {
    var stations = datasets.map(function (d) {
      return d.station;
    });
    if (stations.includes(code)) return code;
    return stations
      .filter(function (station) {
        return station.toLowerCase() === code.toLowerCase();
      })
      .sort()[0];
  }

  // Compares an ISO date(time) string from the backend to a "YYYY-MM-DD" filename date.
  static IsSameDate(isoDateString, yyyyMmDd) {
    if (!isoDateString) return false;
    return isoDateString.substring(0, 10) === yyyyMmDd;
  }
}
