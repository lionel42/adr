// ------------------------------------------------------------------------------
// Used to import a NAS (EBAS NASA-Ames) file as a new or updated dataset.
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------
class CtlImportNewNasData extends CtlImportDataset {
  constructor(container, messageContainer) {
    super(container, messageContainer);

    this.Inject();
  }

  GetModalBody() {
    return (
      "<p>This tool can be used to import your own .nas files.</p>" +
      '<p>The .nas file format should be first tested for mistakes at the <a href="https://ebas-submit-tool.nilu.no/" target="_blank">ebas submission tool</a></p>' +
      "<p><strong>Note:</strong> the import can take a minute or two.</p>" +
      this.GetFileInputHtml()
    );
  }

  GetFileAccept() {
    return ".nas";
  }

  GetUploadUrl() {
    return "/Import/ImportNas";
  }

  GetFileFieldName() {
    return "nasFile";
  }

  GetInvalidFileNameMessage() {
    return "The filename does not correspond to the expected format [station].[start date].[revision date]...";
  }

  GetImportErrorMessage() {
    return "Importing nas file";
  }

  // Parses a "[station].[start date].[revision date]....nas" file name -
  // NAS file names are dot-separated, station/start date/revision are the
  // first three fields.
  ParseFileName(fileName) {
    var baseName = fileName.replace(/\.nas$/i, "");
    var parts = baseName.split(".");
    if (parts.length < 3) return null;

    var startDate = CtlImportDataset.ParseFileNameDate(parts[1]);
    var revisionDate = CtlImportDataset.ParseFileNameDate(parts[2]);
    if (!startDate || !revisionDate) return null;

    return { station: parts[0], startDate: startDate, revisionDate: revisionDate };
  }
}
