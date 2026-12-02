// ------------------------------------------------------------------------------
// This file holds the javascript for the authenticate views
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

$(function () {

    // Set ReturnUrl if present
    if ($("#CtlReturnUrl").length > 0) {
        var returnUrl = GetParameterByName("ReturnUrl");
        $("#CtlReturnUrl").val(returnUrl);
    }

})