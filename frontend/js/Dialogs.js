// ------------------------------------------------------------------------------
// Dialogs (Bootstrap modals). Dialogs of a page are written in its template,
// dialogs of controls are built with DialogHtml; all are opened and closed with
// ShowDialog / HideDialog. ConfirmDialog asks the user to confirm an action.
// ------------------------------------------------------------------------------

// Markup of a dialog, the same as the dialogs written in templates.
// bodyHtml and footerHtml are HTML; the title is text.
function DialogHtml(dialogId, title, bodyHtml, footerHtml) {
  return (
    '<div id="' + dialogId + '" class="modal fade" tabindex="-1" aria-hidden="true">' +
    '  <div class="modal-dialog modal-dialog-centered modal-lg">' +
    '    <div class="modal-content">' +
    '      <div class="modal-header bg-dark text-light">' +
    '        <h5 class="modal-title">' + $("<div>").text(title).html() + "</h5>" +
    '        <button type="button" class="btn-close btn-close-white" data-bs-dismiss="modal" aria-label="Close"></button>' +
    "      </div>" +
    '      <div class="modal-body">' + bodyHtml + "</div>" +
    '      <div class="modal-footer">' + footerHtml + "</div>" +
    "    </div>" +
    "  </div>" +
    "</div>"
  );
}

function Dialog(dialogId) {
  return bootstrap.Modal.getOrCreateInstance(document.getElementById(dialogId));
}

function ShowDialog(dialogId) {
  Dialog(dialogId).show();
}

// Opens or closes a collapsible section of a dialog (e.g. its optional comment)
function SetCollapsed(collapseId, collapsed) {
  var collapse = bootstrap.Collapse.getOrCreateInstance(
    document.getElementById(collapseId),
    { toggle: false }
  );
  if (collapsed) collapse.hide();
  else collapse.show();
}

// Closes a dialog; `then` runs once it is closed (a dialog can't open while
// another is still closing)
function HideDialog(dialogId, then) {
  if (then) {
    document
      .getElementById(dialogId)
      .addEventListener("hidden.bs.modal", then, { once: true });
  }
  Dialog(dialogId).hide();
}

// Asks to confirm an action: a promise of true (confirmed) or false (cancelled).
// options: { title, message (text), confirmText, danger (red button, default) }
function ConfirmDialog(options) {
  var dialogId = "ConfirmDialog";
  if (document.getElementById(dialogId) === null) {
    $("body").append(
      DialogHtml(
        dialogId,
        "",
        '<p class="confirmDialogMessage"></p>',
        '<button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Cancel</button>' +
          '<button type="button" class="btn confirmDialogButton"></button>'
      )
    );
  }
  var dialog = $("#" + dialogId);
  dialog.find(".modal-title").text(options.title);
  dialog.find(".confirmDialogMessage").text(options.message);

  return new Promise(function (resolve) {
    var confirmed = false;
    dialog
      .find(".confirmDialogButton")
      .attr("class", "btn confirmDialogButton " + (options.danger === false ? "btn-primary" : "btn-danger"))
      .text(options.confirmText || "Confirm")
      .off("click")
      .on("click", function () {
        confirmed = true;
        HideDialog(dialogId);
      });
    dialog.one("hidden.bs.modal", function () {
      resolve(confirmed);
    });
    ShowDialog(dialogId);
  });
}
