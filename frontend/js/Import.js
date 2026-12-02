// ------------------------------------------------------------------------------
// Holds all the javascript for the Import page
// Author: Tino Heuberger, Lionel Constantin
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

var messageContainer = "#MessageContainer";

// The import formats offered on this page, each rendered as its own tab.
var ImportControls = [
  { title: "CSV", controlClass: CtlImportNewCsvData },
  { title: "NAS", controlClass: CtlImportNewNasData },
];

$(function () {
  BuildImportTabs(ImportControls);
});

// Builds the tab buttons + tab panes for #myTab/#myTabContent from the given
// list of { title, controlClass } entries, then instantiates each control
// into its own pane.
function BuildImportTabs(controls) {
  var tabsHtml = "";
  var panesHtml = "";

  controls.forEach(function (control, index) {
    var tabId = "ImportTab" + index;
    var paneId = "ImportPane" + index;
    var isActive = index === 0;

    tabsHtml +=
      '<li class="nav-item" role="presentation">' +
      '<button class="nav-link' +
      (isActive ? " active" : "") +
      '" id="' +
      tabId +
      '" data-bs-toggle="tab" data-bs-target="#' +
      paneId +
      '" type="button" role="tab" aria-selected="' +
      (isActive ? "true" : "false") +
      '">' +
      control.title +
      "</button>" +
      "</li>";

    panesHtml +=
      '<div class="tab-pane fade' +
      (isActive ? " show active" : "") +
      '" id="' +
      paneId +
      '" role="tabpanel" aria-labelledby="' +
      tabId +
      '"></div>';
  });

  $("#myTab").html(tabsHtml);
  $("#myTabContent").html(panesHtml);

  controls.forEach(function (control, index) {
    new control.controlClass("#ImportPane" + index, messageContainer);
  });
}
