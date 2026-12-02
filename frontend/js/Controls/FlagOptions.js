// ------------------------------------------------------------------------------
// Shared flag option definitions used by CtlFlagData and CtlFlagDataRange
// ------------------------------------------------------------------------------

// No 000 (valid): it is the absence of flags, not a flag. A point is made valid
// again by removing its flags.
const FlagOptions = [
  {
    value: "147",
    title:
      "Below theoretical detection limit or formal Q/A limit, but a value has been measured and reported and is considered valid",
    label: "V - Below detection limit",
  },
  {
    value: "559",
    title: "Unspecified contamination or local influence, but considered valid",
    label: "V - Local event",
  },
  {
    value: "653",
    title:
      "Sampling period shorter than normal, considered representative. Observed values reported",
    label: "V - Sampling period shorter than normal",
  },
  {
    value: "654",
    title:
      "Sampling period longer than normal, considered representative. Observed values reported",
    label: "V - Sampling period longer than normal",
  },
  {
    value: "999",
    title: "Missing measurement, unspecified reason",
    label: "I - Invalid",
  },
];

// The <option> tags of a flag select, from FlagOptions, the label prefixed with
// the value. withPlaceholder: first a "Choose a flag…" option
// (value ""), so that no flag is set without choosing one
function GetFlagOptionsHtml(withPlaceholder = false) {
  var placeholder = withPlaceholder ? '<option value="">Choose a flag…</option> ' : "";
  return (
    placeholder +
    FlagOptions.map(
      (option) =>
        `<option title="${option.title}" value="${option.value}">${option.value} - ${option.label}</option>`
    ).join(" ")
  );
}

// Returns the human-readable label for a flag value (backend sends it as a number, FlagOptions keys are zero-padded strings)
function GetFlagLabel(flagValue, onlyNumber = false) {
  var padded = String(flagValue).padStart(3, "0");
  if (onlyNumber) return padded;
  // (000: set by earlier versions, means no flag)
  if (padded === "000") return "000 - V - Valid";
  var option = FlagOptions.find((o) => o.value === padded);
  return option ? `${padded} - ${option.label}` : String(flagValue);
}
