// ------------------------------------------------------------------------------
// Defines basic structure for controls
// Author: Tino Heuberger
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------
class BaseControl {
  html = "";
  constructor(container) {
    this.Container = container;
  }
  InjectHtml() {
    $(this.Container).append(this.html);
  }
}
