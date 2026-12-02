// ------------------------------------------------------------------------------
// Shared accessor for the /QATool/GetDatasets endpoint, so pages/controls don't
// each duplicate the ajax call.
// Copyright: © 2018 Empa
// ------------------------------------------------------------------------------
class CtlDatasetsRepository {
  static _cachedDatasets = null;

  // Returns a Promise resolving to the dataset list. Cached after the first
  // successful request; pass forceRefresh=true to bypass the cache and re-fetch.
  static async GetDatasets(forceRefresh = false) {
    if (!forceRefresh && CtlDatasetsRepository._cachedDatasets !== null) {
      CtlDatasetsRepository._HandleDatasets(CtlDatasetsRepository._cachedDatasets);
      return CtlDatasetsRepository._cachedDatasets;
    }

    var data;
    try {
      data = await $.ajax({
        type: "GET",
        url: "/QATool/GetDatasets",
        dataType: "json",
        contentType: "application/json; charset=utf-8",
      });
    } catch (jqXHR) {
      new CtlMessageRenderer(
        "#MessageContainer",
        "error",
        jqXHR.status === 403
          ? "You don't have the QA right on any station. " + ContactAdminText()
          : AjaxErrorMessage(jqXHR, "Could not load the datasets.")
      );
      return [];
    }

    CtlDatasetsRepository._cachedDatasets = data;
    CtlDatasetsRepository._HandleDatasets(data);
    return data;
  }

  // Call after a successful import so the next GetDatasets() reflects it,
  // instead of serving the stale cached list.
  static Invalidate() {
    CtlDatasetsRepository._cachedDatasets = null;
  }

  static _HandleDatasets(data) {
    if (data.length === 0) {
      new CtlMessageRenderer(
        "#MessageContainer",
        "warning",
        "There is no data yet: import a dataset first."
      );
    }
  }
}
