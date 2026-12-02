// ------------------------------------------------------------------------------
// This control opens a dialog to set a comment on a data point
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

// Setup namespaces
class CtlEditComment extends BaseControl {
  modalDialogId = "CtlEditComment";
  modalTitle = "Add a comment";
  modalBody =
    '           <input type = "hidden" id="CtlEditCommentSelectedPointID" /> ' +
    '           <div id="CtlEditCommentPointSelectPanel"><b>Series:</b> <select id="CtlEditCommentSelectPoint" style="width:462px"></select></div>' +
    '           <p><span id="EditCommentPointName"></span></p>' +
    "           <p><b>Comments:</b></p>" +
    '           <textarea id="TbxCommentPoint" rows="10" cols="60"></textarea>';
  modalFooter =
    '           <button type="button" id="BtnSetCommentPoint" class="btn btn-primary">Save comment</button>';
  html = DialogHtml(
    this.modalDialogId,
    this.modalTitle,
    this.modalBody,
    this.modalFooter
  );
  Point = {};
  PlotData = {};
  Saving = false;

  constructor(container) {
    super(container);
    this.InjectHTML();
  }

  InjectHTML() {
    super.InjectHtml();

    $("#CtlEditCommentSelectPoint").change(this.OnSelectedPointChanged.bind(this));
    $("#BtnSetCommentPoint").click(this.SaveComment.bind(this));
    $("#TbxCommentPoint").on("input", this.UpdateSaveButton.bind(this));
  }

  OpenDialog(point, plotData, datasets) {
    this.Point = point;
    this.PlotData = plotData;
    this.Datasets = datasets;

    $("#CtlEditCommentSelectedPointID").val(point.id);
    // A scatter point is two samples, or one when two variables of the same
    // substance are plotted against each other
    var ids = this.Point.id.split(";").filter(function (pointId, index, all) {
      return all.indexOf(pointId) === index;
    });

    // Setup the select with all the points to select
    var select = $("#CtlEditCommentSelectPoint").empty();
    for (var i = 0; i < ids.length; i++) {
      var curPoint = this.GetCurrentPoint(ids[i], datasets);
      var display = curPoint.DatasetName + "." + curPoint.Point.substance;
      select.append($("<option>").val(ids[i]).text(display));
    }
    // Raise the change event, so the UI initializes itself with the selected point
    this.OnSelectedPointChanged();
    // Saving always adds a new comment (existing ones are shown above, not edited
    // here). Not cleared when switching series: the text typed is kept.
    $("#TbxCommentPoint").val("");
    this.UpdateSaveButton();

    ShowDialog(this.modalDialogId);
  }

  OnSelectedPointChanged() {
    var selectedPointId = $("#CtlEditCommentSelectPoint").val();

    var storedPoint = this.GetCurrentPoint(selectedPointId, this.Datasets);
    var date = new Date(storedPoint.Point.startTime);

    var existingComments = storedPoint.Point.comments || [];
    var existingCommentsList =
      existingComments.length > 0
        ? existingComments.map((c) => $("<div>").text(c.text))
        : $("<i>").text("None");

    $("#EditCommentPointName")
      .empty()
      .append(
        $("<b>").text("Date:"),
        document.createTextNode(" " + FormatDateTime(date)),
        "<br />",
        $("<b>").text("Value:"),
        document.createTextNode(" " + storedPoint.Point.value),
        "<br />",
        $("<b>").text("Existing comments:"),
        existingCommentsList
      );
  }

  SaveComment() {
    var selectedPointId = $("#CtlEditCommentSelectPoint").val();
    var comment = $("#TbxCommentPoint").val();
    if (this.Saving || comment.trim() === "") return;

    // Not saved twice by a double click
    this.Saving = true;
    this.UpdateSaveButton();
    $.ajax({
      url: "/QATool/SaveComment",
      type: "POST",
      data: { pointId: selectedPointId, comment: comment },
      complete: function () {
        this.Saving = false;
        this.UpdateSaveButton();
      }.bind(this),
      success: function (result) {
        HideDialog(this.modalDialogId);
        new CtlMessageRenderer(
          messageRenderingContainer,
          "success",
          "Comment saved."
        );
        RefreshPointsData([selectedPointId]);
      }.bind(this),
      error: function (jqXHR, textStatus, errorThrown) {
        new CtlMessageRenderer(
          messageRenderingContainer,
          "error",
          AjaxErrorMessage(jqXHR, "Could not save the comment.")
        );
      },
    });
  }

  // Save is disabled while the comment is empty or being saved
  UpdateSaveButton() {
    var empty = $("#TbxCommentPoint").val().trim() === "";
    $("#BtnSetCommentPoint").prop("disabled", this.Saving || empty);
  }

  GetCurrentPoint(id, datasets) {
    for (var i = 0; i < this.PlotData.length; i++) {
      for (var j = 0; j < this.PlotData[i].Data.length; j++) {
        if (this.PlotData[i].Data[j].id === id) {
          var point = this.PlotData[i].Data[j];

          // Find the corresponding dataset
          for (var k = 0; k < datasets.length; k++) {
            if (datasets[k].id === this.PlotData[i].DatasetId)
              return { DatasetName: datasets[k].name, Point: point };
          }
        }
      }
    }
  }
}
