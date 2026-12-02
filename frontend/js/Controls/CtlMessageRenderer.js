// ------------------------------------------------------------------------------
// This control is used to render and display new messages
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

// Setup a new instance of the control
// container: the jQuery select string to get the container in which to render the message
// type: "success", "info", "warning" or "error"
// message: The message to display
// timeout: Time in seconds after which the message dissapears again
class CtlMessageRenderer {
    constructor(container, type, message, timeout = 10) {
        var title = "";
        var cssClass = type;
        if (type === "success")
            title = "Success:";
        else if (type === "info")
            title = "Info:";
        else if (type === "warning")
            title = "Warning:";
        else if (type === "error") {
            title = "Error:";
            cssClass = "danger";
        }

        else
            throw "Invalid type provided to CtlMessageRenderer! Allowed are 'success', 'info', 'warning' and 'error'";

        var id = Guid();

        // The message may contain server/user data (e.g. file names), so it is set as text
        var element = $("<div>")
            .attr("id", id)
            .css("display", "none")
            .addClass("alert alert-" + cssClass)
            .append($("<strong>").text(title), " ", document.createTextNode(message));

        this.Timeout = timeout;
        this.ID = id;

        // Render the message
        $(container).append(element);
        $("#" + this.ID).fadeIn();

        // Setup timer to remove message again after the specified timeout duration
        setTimeout(function () {
            $("#" + this.ID).fadeOut(function () {$("#" + this.ID).remove();}.bind(this));

        }.bind(this), this.Timeout * 1000);
    }
}