// ------------------------------------------------------------------------------
// Control used to change a preselected dataset
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------
class CtlChangeSelectedTimeseries extends BaseControl {
  constructor(container, preselectedDatasetId, callback) {
    super(container);
    this.Callback = callback;
    this.InjectHtml();
    // Opens on the current dataset
    this.CtlTimeSeriesSelect = new CtlTimeseriesSelect(
      this.Container + " .timeSeriesSelect",
      undefined,
      preselectedDatasetId === undefined
        ? undefined
        : [CtlTimeseriesSelect.ParsePreselection(String(preselectedDatasetId))]
    );
  }

  modalTitle = "Change the reference dataset";
  modalBody = '<div class="timeSeriesSelect"></div>';
  modalFooter = '<button type="button" id="BtnChangeSelectedDataset" class="btn btn-primary">Select</button>';
  modalDialogId = "CtlChangeSelectedTimeseries";
  html = DialogHtml(this.modalDialogId, this.modalTitle, this.modalBody, this.modalFooter);

  InjectHtml() {
    super.InjectHtml();

    $(this.Container).on(
      "click",
      "#BtnChangeSelectedDataset",
      function () {
        if (this.Callback !== undefined) {
          this.Hide();
          this.Callback(this.CtlTimeSeriesSelect.GetSelectedTimeseries());
        }
      }.bind(this)
    );
  }

  Show() {
    ShowDialog("CtlChangeSelectedTimeseries");
  }

  Hide() {
    HideDialog("CtlChangeSelectedTimeseries");
  }
}
