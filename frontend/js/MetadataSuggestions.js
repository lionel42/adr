// ------------------------------------------------------------------------------
// Suggestions for metadata inputs: the values EBAS allows for a field (from the
// reference lists of ebas-io). Shown as a dropdown when the input is clicked, also
// when it is empty, and filtered while typing. Other values can still be typed:
// the server checks them when saving.
// ------------------------------------------------------------------------------

// {lists: {field: [values]}, dependent: {field: {on, values: {value: [values]}}},
//  descriptions: {field: {value: explanation}}}
var metadataSuggestions = { lists: {}, dependent: {}, descriptions: {} };

function LoadMetadataSuggestions(callback) {
  $.ajax({
    url: "/Manage/MetadataSuggestions",
    type: "GET",
    dataType: "json",
    success: function (result) {
      metadataSuggestions = result;
      if (callback) callback();
    },
    // Without suggestions the inputs still work
    error: function () {
      if (callback) callback();
    },
  });
}

// Whether a field has suggestions
function HasSuggestions(key) {
  return key in metadataSuggestions.lists || key in metadataSuggestions.dependent;
}

// The suggested values of a field, as {label, value, desc} (desc: EBAS's
// explanation of the value, if any). `context` gives the values the dependent
// lists need: {instr_type: "online_gc", component: ["ethane", ...]}.
function SuggestedValues(key, context) {
  var values = [];
  if (key in metadataSuggestions.lists) {
    values = metadataSuggestions.lists[key];
  } else if (key in metadataSuggestions.dependent) {
    var dependent = metadataSuggestions.dependent[key];
    [].concat((context || {})[dependent.on] || []).forEach(function (value) {
      (dependent.values[value] || []).forEach(function (suggestion) {
        if (values.indexOf(suggestion) < 0) values.push(suggestion);
      });
    });
    values.sort();
  }
  var texts = (metadataSuggestions.descriptions || {})[key] || {};
  return values.map(function (value) {
    return { label: value, value: value, desc: texts[value] || "" };
  });
}

// Show a dropdown with getValues() on an input: strings, or objects {label, value,
// desc} (label shown, value set, desc shown below in small). Typing searches the
// labels and descriptions. onSelect(item) runs after a choice.
function AttachSuggestions(input, getValues, onSelect) {
  input = $(input);
  input
    .addClass("suggestInput")
    .autocomplete({
      minLength: 0,
      delay: 0,
      source: function (request, response) {
        // Values starting with the typed text first, then the others containing it
        var term = request.term.toLowerCase();
        var starting = [];
        var containing = [];
        getValues().forEach(function (item) {
          var text = (typeof item === "string" ? item : item.label).toLowerCase();
          var position = text.indexOf(term);
          if (position === 0) starting.push(item);
          else if (position > 0 || (item.desc || "").toLowerCase().indexOf(term) >= 0) {
            containing.push(item);
          }
        });
        response(starting.concat(containing));
      },
      select: function (event, ui) {
        // "change", not "input": the autocomplete searches again on "input",
        // which reopened the dropdown with only the chosen value
        input.val(ui.item.value).trigger("change");
        if (onSelect) onSelect(ui.item);
        return false;
      },
    })
    .on("click", function () {
      // Every value on click; typing filters them
      input.autocomplete("search", "");
    });
  input.autocomplete("instance")._renderItem = function (ul, item) {
    var entry = $("<div>").append($("<span>").text(item.label));
    if (item.desc) entry.append($("<small class='suggestDesc'>").text(item.desc));
    return $("<li>").append(entry).appendTo(ul);
  };
}
