# Frontend

Static HTML/CSS/JavaScript, served by the FastAPI backend. The page templates (Jinja2)
are in [`backend/templates/`](../backend/templates); this folder holds the assets they
load. Setup is described in the main [Readme](../Readme.md).

## Libraries

All served from `lib/`, none from an external site:

- jQuery, jQuery UI
- Bootstrap 5.3 (with its dark mode) and Bootstrap Icons
- Chart.js, with the zoom plugin, hammer.js, the luxon date adapter and
  chartjs-chart-boxplot (violin and box plots)
- pikaday (date picker)
- js-cookie

## Structure

```
frontend/
├── css/         # One stylesheet per page, site.css shared
├── js/          # One script per page (QATool.js, Import.js, Manage.js, ...)
│   ├── site.js  # Shared helpers: theme (auto/light/dark), values kept in localStorage
│   └── Controls/  # Reusable UI controls (plots, flagging, time series selection, ...)
├── lib/         # Third-party libraries
└── images/      # Logos, icons
```

## Notes

- The QA tool selection is remembered in the browser's local storage. Links can
  preselect time series and variables:
  `/QATool?preselectDatasets=1@benzene;1@benzene&preselectVariables=area;rt`.
- Requests that change something must not be GET requests (the backend rejects
  cross-site requests, see the [backend README](../backend/README.md#cross-site-requests-csrf)).
