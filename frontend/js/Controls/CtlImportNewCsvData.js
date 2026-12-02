// ------------------------------------------------------------------------------
// Used to import new data for a live dataset
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------
class CtlImportNewCsvData extends CtlImportDataset {
  constructor(container, messageContainer) {
    super(container, messageContainer);

    this.Inject();
  }

  GetModalBody() {
    return (
      "<p>Supported are only .csv files that conform to the custom csv import format as specified by Empa</p>" +
      '<p>The CSV format is described in the <a href="/Help#import" target="_blank">help</a>.</p>' +
      '   <table class="formTable">' +
      "     <tr>" +
      '       <td style="min-width: 120px">' +
      '         <span class="propertyTitle">Date format:</span>' +
      "       </td>" +
      "       <td>" +
      '         <select id="CtlDateFormatSelect">' +
      "           <option>%d.%m.%Y %H:%M:%S</option>" +
      "           <option>%d.%m.%y %H:%M:%S</option>" +
      "           <option>%d/%m/%Y %H:%M:%S</option>" +
      "           <option>%Y-%m-%d %H:%M:%S</option>" +
      "           <option>%y%m%d.%H%M</option>" +
      "         </select>" +
      "       </td>" +
      "       <td>" +
      "         <div>" +
      '           <span class="customDateFormatTitle">Or use a' +
      '             <a href="https://docs.python.org/3/library/datetime.html#strftime-and-strptime-format-codes"' +
      '                  target="_blank">custom format</a>:</span>' +
      '           <input type="text" id="TbxCustomDateFormat"></input>' +
      "         </div>" +
      "       </td>" +
      "     </tr>" +
      "     <tr>" +
      "       <td>" +
      '         <span class="propertyTitle">File:</span>' +
      "       </td>" +
      '       <td colspan="2">' +
      this.GetFileInputHtml() +
      "       </td>" +
      "     </tr>" +
      "   </table>"
    );
  }

  GetFileAccept() {
    return ".csv";
  }

  GetUploadUrl() {
    return "/Import/ImportCSV";
  }

  GetFileFieldName() {
    return "csvFile";
  }

  GetInvalidFileNameMessage() {
    return "The filename does not correspond to the format [station]_[dataset]_[revision]";
  }

  GetImportErrorMessage() {
    return "Importing csv file, check file name and contents, make sure the file is in UTF-8 and you use the correct date format";
  }

  AppendExtraFormData(formData) {
    formData.append("dateFormat", this.GetDateFormat());
  }

  GetDateFormat() {
    var customFormat = $("#TbxCustomDateFormat").val();
    var selectedFormat = $("#CtlDateFormatSelect").val();

    if (customFormat != "") return customFormat;
    else return selectedFormat;
  }

  // Parses a "[station]_[dataset]_[revision].csv" file name.
  ParseFileName(fileName) {
    var baseName = fileName.replace(/\.csv$/i, "");
    var parts = baseName.split("_");
    // The dates are YYYYMMDD exactly (the server reads them so)
    if (parts.length !== 3 || !/^\d{8}$/.test(parts[1]) || !/^\d{8}$/.test(parts[2]))
      return null;

    var startDate = CtlImportDataset.ParseFileNameDate(parts[1]);
    var revisionDate = CtlImportDataset.ParseFileNameDate(parts[2]);
    if (!startDate || !revisionDate) return null;

    return { station: parts[0], startDate: startDate, revisionDate: revisionDate };
  }
}
