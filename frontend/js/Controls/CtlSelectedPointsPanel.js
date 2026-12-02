// ------------------------------------------------------------------------------
// Shows the flags and comments of the currently selected point(s), when there
// are few enough of them to display. Lets the user delete individual
// flags/comments if they have permission to do so.
// ------------------------------------------------------------------------------

class CtlSelectedPointsPanel extends BaseControl {
  constructor(container) {
    super(container);
    this.PlotData = [];
    this.Datasets = [];
    this.SelectedPoints = [];

    // Deleting asks first: it can't be undone, and the cross is easy to hit
    $(this.Container).on(
      "click",
      ".selectedPointDeleteFlag",
      function (e) {
        var button = $(e.currentTarget);
        this.ConfirmDelete("flag", button).then(
          function (confirmed) {
            if (confirmed) this.DeleteFlag(button.data("flagId"));
          }.bind(this)
        );
      }.bind(this)
    );
    $(this.Container).on(
      "click",
      ".selectedPointDeleteComment",
      function (e) {
        var button = $(e.currentTarget);
        this.ConfirmDelete("comment", button).then(
          function (confirmed) {
            if (confirmed) this.DeleteComment(button.data("commentId"));
          }.bind(this)
        );
      }.bind(this)
    );
  }

  // Call whenever the selection, or the underlying plot data, changes
  Refresh(selectedPoints, plotData, datasets) {
    this.SelectedPoints = selectedPoints || [];
    this.PlotData = plotData || [];
    this.Datasets = datasets || [];

    if (this.SelectedPoints.length > MAX_SELECTED_POINTS_TO_DISPLAY) return;

    this.SelectedPoints.forEach(
      function (pointId) {
        // getElementById: point ids contain substance names, which may not be
        // valid in a jQuery selector
        $(document.getElementById("PointDetailsSlot_" + pointId))
          .empty()
          .append(this.RenderPoint(pointId));
      }.bind(this)
    );
  }

  // Resolves a point id to its data + dataset/substance, scanning plotData
  // the same way CtlEditComment.GetCurrentPoint does.
  FindPoint(pointId) {
    for (var i = 0; i < this.PlotData.length; i++) {
      for (var j = 0; j < this.PlotData[i].Data.length; j++) {
        if (this.PlotData[i].Data[j].id === pointId) {
          var dataset = undefined;
          for (var k = 0; k < this.Datasets.length; k++) {
            if (this.Datasets[k].id == this.PlotData[i].DatasetId) {
              dataset = this.Datasets[k];
              break;
            }
          }
          return {
            Point: this.PlotData[i].Data[j],
            Substance: this.PlotData[i].Substance,
            DatasetName: dataset ? dataset.name : this.PlotData[i].DatasetId,
          };
        }
      }
    }
    return undefined;
  }

  // Builds the card as elements; all server data is set with .text() so it
  // can never be interpreted as HTML.
  RenderPoint(pointId) {
    var found = this.FindPoint(pointId);
    if (!found) return null;

    var point = found.Point;
    var date = new Date(point.startTime);

    var flags = (point.flags || []).map(this.RenderFlag.bind(this));
    var comments = (point.comments || []).map(this.RenderComment.bind(this));

    return $('<div class="selectedPointCard">').append(
      $("<b>").text(found.DatasetName + "." + found.Substance),
      "<br />",
      $("<span>").text(FormatDateTime(date)),
      this.RenderSection("Flags", flags, "No flags"),
      this.RenderSection("Comments", comments, "No comments")
    );
  }

  RenderSection(title, items, emptyText) {
    return $('<div class="selectedPointSection">').append(
      $("<u>").text(title),
      items.length > 0
        ? items
        : $('<div class="selectedPointEmpty">').text(emptyText)
    );
  }

  RenderFlag(flag) {
    var item = $('<div class="selectedPointItem">').append(
      $("<span>").text(
        GetFlagLabel(flag.value) +
          (flag.createdBy ? " (by " + flag.createdBy + ")" : "")
      )
    );
    // The server says who can delete what (rights on the dataset's station)
    if (flag.canDelete) {
      item.append(
        $('<span class="selectedPointDelete selectedPointDeleteFlag">')
          .attr("title", "Delete this flag")
          .attr("data-flag-id", flag.flagId)
          .html("&times;")
      );
    }
    return item;
  }

  RenderComment(comment) {
    var item = $('<div class="selectedPointItem">').append(
      $("<span>").text(
        comment.text + (comment.createdBy ? " (by " + comment.createdBy + ")" : "")
      )
    );
    if (comment.canDelete) {
      item.append(
        $('<span class="selectedPointDelete selectedPointDeleteComment">')
          .attr("title", "Delete this comment")
          .attr("data-comment-id", comment.commentId)
          .html("&times;")
      );
    }
    return item;
  }

  // Asks to confirm deleting the flag or comment of a delete button (a promise of
  // true when confirmed), quoting it as shown in the panel
  ConfirmDelete(what, button) {
    return ConfirmDialog({
      title: "Delete " + what,
      message:
        "Delete the " + what + " \u201c" + button.prev("span").text() + "\u201d? " +
        "This can't be undone.",
      confirmText: "Delete",
    });
  }

  DeleteFlag(flagId) {
    $.ajax({
      url: "/QATool/DeleteFlag?flagId=" + encodeURIComponent(flagId),
      type: "DELETE",
      success: function (result) {
        if (result.success) {
          // Refetch rather than splice locally: deleting a flag also adds an
          // audit comment server-side, which we want to pick up too.
          RefreshPointsData(this.SelectedPoints);
        } else {
          new CtlMessageRenderer(messageRenderingContainer, "error", result.message);
        }
      }.bind(this),
      error: function (jqXHR) {
        new CtlMessageRenderer(
          messageRenderingContainer,
          "error",
          AjaxErrorMessage(jqXHR, "Could not delete the flag.")
        );
      },
    });
  }

  DeleteComment(commentId) {
    $.ajax({
      url: "/QATool/DeleteComment?commentId=" + encodeURIComponent(commentId),
      type: "DELETE",
      success: function (result) {
        if (result.success) {
          RefreshPointsData(this.SelectedPoints);
        } else {
          new CtlMessageRenderer(messageRenderingContainer, "error", result.message);
        }
      }.bind(this),
      error: function (jqXHR) {
        new CtlMessageRenderer(
          messageRenderingContainer,
          "error",
          AjaxErrorMessage(jqXHR, "Could not delete the comment.")
        );
      },
    });
  }
}
