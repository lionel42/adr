// ------------------------------------------------------------------------------
// Station metadata page: suggestions for the inputs, and filling the form from
// the station list of EBAS (ebas-io reference lists).
// ------------------------------------------------------------------------------

$(function () {
  var form = $("#StationMetadataForm");
  if (!form.data("can-edit")) return;

  LoadMetadataSuggestions(function () {
    form.find("input[type=text]").each(function () {
      var key = this.name;
      if (HasSuggestions(key)) {
        AttachSuggestions(this, function () {
          return SuggestedValues(key);
        });
      }
    });
  });
});

// Fill the form with what EBAS has for the station (saved with "Save")
function FillStationFromEbas() {
  var form = $("#StationMetadataForm");
  var code = form.find("input[name=code]").val();
  var note = $("#EbasStationNote");
  $.ajax({
    url: "/Manage/EbasStation?code=" + encodeURIComponent(code),
    type: "GET",
    dataType: "json",
    success: function (result) {
      note.show().removeClass("alert-warning alert-info");
      if (!result.found) {
        note.addClass("alert-warning").text("EBAS has no station " + code + ".");
        return;
      }
      var keys = Object.keys(result.values);
      keys.forEach(function (key) {
        form.find("input[name=" + key + "]").val(result.values[key]);
      });
      var text =
        "Filled " + keys.length + " fields from the EBAS station list: check them and save.";
      if (result.lab_code) {
        text +=
          " EBAS lists " +
          result.lab_code +
          (result.organization ? " (" + result.organization + ")" : "") +
          " as organization of the station.";
      }
      note.addClass("alert-info").text(text);
    },
    error: function (jqXHR) {
      note
        .show()
        .removeClass("alert-info")
        .addClass("alert-warning")
        .text(AjaxErrorMessage(jqXHR, "Could not read the EBAS station list"));
    },
  });
}
