// ------------------------------------------------------------------------------
// Shows the footprint image(s) for the currently selected point(s), when
// there are few enough of them to display (see MAX_SELECTED_POINTS_TO_DISPLAY),
// in the dedicated area below the plots.
// ------------------------------------------------------------------------------

var footPrintLocationTemplate =
  "https://folk.nilu.no/~sabine/SVAR/SVAR-regional-ES-{station}4days_{year}-{month}-{day}.jpg";

class CtlFootprintPanel extends BaseControl {
  constructor(container) {
    super(container);
    this.SelectedPoints = [];
    this.RequestToken = 0;
  }

  // Call whenever the selection changes. Fetches the point + footprint info
  // for each selected point id and renders it into that point's own
  // per-point slot (see QATool.js#BuildSelectedPointRows), so it shows up
  // next to that point's details. Each point renders as soon as its own
  // data is ready, independently of the others.
  Refresh(selectedPoints) {
    this.SelectedPoints = selectedPoints || [];
    var requestToken = ++this.RequestToken;

    if (this.SelectedPoints.length > MAX_SELECTED_POINTS_TO_DISPLAY) return;

    this.SelectedPoints.forEach(
      function (pointId) {
        $.ajax({
          url: "/QATool/GetPoint?pointId=" + encodeURIComponent(pointId),
          type: "GET",
          // Loads in the background, without the loading animation
          global: false,
          success: function (point) {
            if (requestToken !== this.RequestToken) return;

            this.BuildFootprintCard(
              point,
              function (card) {
                if (requestToken !== this.RequestToken) return;

                // getElementById: point ids may not be valid jQuery selectors
                $(document.getElementById("FootprintSlot_" + pointId))
                  .empty()
                  .append(card);
              }.bind(this)
            );
          }.bind(this),
        });
      }.bind(this)
    );
  }

  // Builds the footprint card element for a single point and passes it to callback.
  BuildFootprintCard(point, callback) {
    // The day in UTC, like the data
    var date = new Date(point.startTime);
    var year = date.getUTCFullYear().toString();
    var month = this.pad(date.getUTCMonth() + 1, 2);
    var day = this.pad(date.getUTCDate(), 2);
    var dateString = year + "-" + month + "-" + day;

    var pointInfo = $('<div class="footPrintInfo">');
    var addInfo = function (label, text) {
      if (pointInfo.children().length) pointInfo.append("<br />");
      pointInfo.append($("<b>").text(label), document.createTextNode(" " + text));
    };
    addInfo("Dataset:", point.dataset.name + " (" + point.dataset.station + ")");
    addInfo("Date:", dateString);

    var showCard = function (content) {
      callback($('<div class="footPrintCard">').append(pointInfo, content));
    };
    var showNotAvailable = function (reason) {
      showCard(
        $('<div class="footPrintNotAvailable">').text(
          "No footprint available. " +
            reason +
            " Make sure the GAW id field is given and right in the station's" +
            " metadata (Manage > Stations > Metadata)."
        )
      );
    };

    // Footprints are named by the EBAS station code (e.g. CH0001G), found by the
    // backend from the station code or its GAW id
    var station = point.footprintStation;
    if (!station) {
      showNotAvailable("Station " + point.dataset.station + " has no GAW id.");
      return;
    }
    var gawId = point.stationGawId;
    addInfo("Footprint station:", station + (gawId ? " (GAW id " + gawId + ")" : ""));

    var url = footPrintLocationTemplate
      .replace("{station}", station)
      .replace("{year}", year)
      .replace("{month}", month)
      .replace("{day}", day);
    urlExists(url, function (exists) {
      if (exists) showCard($('<img class="footPrintDisplay">').attr("src", url));
      else showNotAvailable("None for " + station + " on " + dateString + ".");
    });
  }

  pad(value, length) {
    return value.toString().length < length
      ? this.pad("0" + value, length)
      : value;
  }
}
