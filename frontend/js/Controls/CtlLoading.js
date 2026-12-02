// ------------------------------------------------------------------------------
// This control displays a spinning loading animation (divLoading)
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------

// Shown while a jQuery request runs (jQuery counts them: $.active), and while
// other work marked with Show() / Hide() runs (e.g. a fetch, or drawing plots).
// Requests made with `global: false` don't show it (background loads).
class CtlLoading {
  html = '<div id="divLoading"></div >';
  // Show() calls not yet matched by Hide()
  busy = 0;

  constructor(container) {
    this.InjectHtml(container);
    $(document).on("ajaxStart ajaxStop", this.Update.bind(this));
  }

  InjectHtml(container) {
    $(container).append(this.html);
  }

  // Marks work other than a jQuery request as running: call Hide() once when done
  Show() {
    this.busy++;
    this.Update();
  }

  Hide() {
    this.busy = Math.max(0, this.busy - 1);
    this.Update();
  }

  Update() {
    $("#divLoading").toggleClass("show", this.busy > 0 || $.active > 0);
  }

  // Singleton
  static instance;

  static GetInstance() {
    if (this.instance === undefined) {
      this.instance = new CtlLoading("body");
    }

    return this.instance;
  }
}

// Created right away (the scripts are at the end of <body>), so it follows the
// requests the pages start when ready
CtlLoading.GetInstance();
