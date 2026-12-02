// ------------------------------------------------------------------------------
// This control is used to flag data selected in the QATool
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

// Setup namespace
class CtlFlagData extends BaseControl {
  modalDialogId = "CtlFlagPoints";
  modalTitle = "Flag selected points";
  modalBody =
    '           <input type="hidden" id="CtlSetFlagsSelectedPoints" />' +
    '           <p>You have selected <b><span id="CtlFlagPointsNumSelected"></span> point(s)!</b></p>' +
    '           <p>Flag these points as: <select id="CtlFlagPointsFlagSelect">' +
    GetFlagOptionsHtml(true) +
    "           </select ></p > " +
    "           <div>" +
    '               <input type="checkbox" class="checkbox" id="CtlFlagAllSubstances">' +
    '               <label for="CtlFlagAllSubstances">Flag all substances of the same date / time</label>' +
    "           </div>" +
    '           <p><a class="btn btn-outline-secondary" data-bs-toggle="collapse" href="#CtlFlagsCollapsableComment" role="button" aria-expanded="false" aria-controls="multiCollapseExample1">Optional: Set a comment</a></p>' +
    '           <div class="collapse multi-collapse" id="CtlFlagsCollapsableComment">' +
    '               <div class="card card-body">' +
    "                   <b>Comment:</b><br />" +
    '                   <textarea id="CtlFlagPointsCommentBox"></textarea>' +
    "               </div>" +
    "           </div>";
  modalFooter =
    '           <button type="button" id="CtlFlagPointsBtnSetFlags" class="btn btn-primary">Set flags</button>';

  html = DialogHtml(
    this.modalDialogId,
    this.modalTitle,
    this.modalBody,
    this.modalFooter
  );

  constructor(container, messageContainer, callbackFlagsSet) {
    super(container);
    this.InjectHtml();
    this.MessageContainer = messageContainer;
    this.CallbackFlagsSet = callbackFlagsSet;
    $(this.Container).on(
      "click",
      "#CtlFlagPointsBtnSetFlags",
      function () {
        this.SetFlags();
      }.bind(this)
    );
  }

  // Each time for new points: no flag chosen, no comment
  Show(selectedPoints) {
    this.SelectedPoints = selectedPoints;

    $("#CtlFlagPointsNumSelected").html(selectedPoints.length);
    $("#CtlFlagPointsFlagSelect").val("");
    $("#CtlFlagPointsCommentBox").val("");
    SetCollapsed("CtlFlagsCollapsableComment", true);
    $("#CtlSetFlagsSelectedPoints").val(selectedPoints.join(";"));
    ShowDialog("CtlFlagPoints");
    $("#CtlFlagAllSubstances").prop("checked", false);
  }
  SetFlags() {
    var points = $("#CtlSetFlagsSelectedPoints").val();
    if ($("#CtlFlagPointsFlagSelect").val() === "") {
      new CtlMessageRenderer(this.MessageContainer, "error", "Choose a flag.");
      return;
    }

    DisableUntilDone("#CtlFlagPointsBtnSetFlags", $.ajax({
      url: "/QATool/SetFlagsOnPoints",
      type: "POST",
      data: {
        pointIds: points,
        flag: $("#CtlFlagPointsFlagSelect").val(),
        comment: $("#CtlFlagPointsCommentBox").val(),
        flagAllSubstances: $("#CtlFlagAllSubstances").is(":checked"),
      },
      success: function (result) {
        if (result.success) {
          new CtlMessageRenderer(
            this.MessageContainer,
            "success",
            "Flags set."
          );
          HideDialog("CtlFlagPoints");
          this.CallbackFlagsSet($("#CtlFlagAllSubstances").is(":checked"));
        }
        else {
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
}
