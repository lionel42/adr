// ------------------------------------------------------------------------------
// Holds all the javascript for the dataset metadata page (NAS file header):
// global values, values of single columns, persons and organization.
// ------------------------------------------------------------------------------

var messageContainer = "#MessageContainer";
var datasetId = GetParameterByName("dataset_id");
// Last data from the server, and the edited state
var metadata = undefined;
var fieldsByKey = {};
var state = undefined;

$(function () {
  $("#OriginatorAdd").on("change", function () {
    AddPerson("originator", this);
  });
  $("#SubmitterAdd").on("change", function () {
    AddPerson("submitter", this);
  });
  $("#OrganizationSelect").on("change", function () {
    state.institution_id = this.value ? Number(this.value) : null;
  });
  LoadMetadataSuggestions(LoadMetadata);
});

function LoadMetadata() {
  $.ajax({
    url: "/Manage/GetDatasetMetadata?dataset_id=" + encodeURIComponent(datasetId),
    type: "GET",
    dataType: "json",
    success: SetMetadata,
    error: function (jqXHR) {
      new CtlMessageRenderer(
        messageContainer,
        "error",
        AjaxErrorMessage(jqXHR, "Could not load the metadata of the dataset")
      );
    },
  });
}

// Take the data of the server as the new state
function SetMetadata(result) {
  metadata = result;
  fieldsByKey = {};
  result.fields.forEach(function (field) {
    fieldsByKey[field.key] = field;
  });
  state = StateFrom(result);
  Render();
}

// QA blocks of the server as state: a column block overriding a global block has
// that block (the object) as `parent`
function QaBlocksFrom(serverBlocks) {
  var blocks = serverBlocks.map(function (block) {
    return {
      substance: block.substance,
      variable: block.variable,
      values: Object.assign({}, block.values),
      parent: null,
      // Field key -> message; error: message about the block itself
      errors: {},
      error: "",
    };
  });
  serverBlocks.forEach(function (block, index) {
    if (block.parent !== null && block.parent !== undefined) blocks[index].parent = blocks[block.parent];
  });
  return blocks;
}

function StateFrom(source) {
  return {
    values: source.values.map(function (value) {
      return Object.assign({ error: "" }, value);
    }),
    qa_blocks: QaBlocksFrom(source.qa_blocks),
    institution_id: source.institution_id,
    originator: source.originator.slice(),
    submitter: source.submitter.slice(),
  };
}

function FieldLabel(key) {
  var field = fieldsByKey[key];
  if (!field) return key;
  return field.tag + (field.required ? " *" : "");
}

function Render() {
  var dataset = metadata.dataset;
  $("#DatasetTitle").text(dataset.name + " (" + dataset.station + ")");
  $(".editOnly").toggle(metadata.can_edit);
  $("#ReadOnlyNote")
    .toggle(!metadata.can_edit)
    .empty()
    .append(
      $("<i class='bi bi-lock-fill'>"),
      " ",
      document.createTextNode(
        dataset.locked
          ? "Read-only: the dataset is locked. Someone with the Delete right on station " +
              dataset.station +
              " can unlock it (Datasets tab)."
          : "Read-only: changing the metadata needs the Import right on station " +
              dataset.station +
              ". " +
              ContactAdminText()
      )
    );

  var missing = $("#MissingPanel").toggle(metadata.missing.length > 0).empty();
  if (metadata.missing.length) {
    missing.append(
      $("<strong>").text("Missing for a NAS file: "),
      document.createTextNode(metadata.missing.join(", "))
    );
  }

  $("#StationMetadataLink").attr(
    "href",
    "/Manage/StationMetadata?code=" + encodeURIComponent(dataset.station)
  );
  var stationValues = $("#StationValues").empty();
  metadata.station_values.forEach(function (item) {
    stationValues.append(
      $("<dt class='col-sm-4'>").text(item.tag),
      $("<dd class='col-sm-8'>").text(item.value)
    );
  });
  if (!metadata.station_values.length) {
    stationValues.append($("<dd class='col-12 text-muted'>").text("No station metadata yet"));
  }

  RenderOrganization();
  RenderPersons("originator", "#OriginatorList", "#OriginatorAdd");
  RenderPersons("submitter", "#SubmitterList", "#SubmitterAdd");
  RenderValues();
  RenderQaBlocks();
  RenderSelects();
}

function RenderOrganization() {
  var select = $("#OrganizationSelect").empty();
  select.append(
    $("<option value=''>").text(
      metadata.station_institution
        ? "-- Institution of the station: " + metadata.station_institution + " --"
        : "-- No organization --"
    )
  );
  metadata.institutions.forEach(function (institution) {
    select.append($("<option>").val(institution.id).text(institution.label));
  });
  select.val(state.institution_id ? String(state.institution_id) : "");
  select.prop("disabled", !metadata.can_edit);
}

function PersonLabel(id) {
  var person = metadata.persons.find(function (p) {
    return p.id === id;
  });
  return person ? person.label : "Unknown person " + id;
}

function RenderPersons(role, listId, addId) {
  var ids = state[role];
  var list = $(listId).empty();
  ids.forEach(function (id, index) {
    var item = $("<li>").text(PersonLabel(id));
    if (metadata.can_edit) {
      if (index > 0) {
        item.append(
          $("<button type='button' class='btn btn-link btn-sm' title='Move up'>")
            .text("↑")
            .on("click", function () {
              ids.splice(index - 1, 0, ids.splice(index, 1)[0]);
              Render();
            })
        );
      }
      item.append(
        $("<button type='button' class='btn btn-link btn-sm text-danger' title='Remove'>")
          .text("×")
          .on("click", function () {
            ids.splice(index, 1);
            Render();
          })
      );
    }
    list.append(item);
  });
  if (!ids.length) list.append($("<li class='text-muted'>").text("None"));

  var add = $(addId).empty();
  add.append($("<option value=''>").text("-- Add a person --"));
  metadata.persons.forEach(function (person) {
    if (ids.indexOf(person.id) < 0) {
      add.append($("<option>").val(person.id).text(person.label));
    }
  });
}

function AddPerson(role, select) {
  if (!select.value) return;
  state[role].push(Number(select.value));
  Render();
}

// What the lists depending on other values need for `value`: the instrument type
// (of its column, else global) and the component (its substance, else all)
function SuggestionContext(value) {
  var find = function (key, substance) {
    return state.values.find(function (other) {
      return other.key === key && other.substance === substance && other.value;
    });
  };
  var instrType = (value.substance !== null && find("instr_type", value.substance)) || find("instr_type", null);
  var components = value.substance !== null
    ? [value.substance]
    : metadata.columns.map(function (column) {
        return column.substance;
      });
  return { instr_type: instrType ? instrType.value : null, component: components };
}

function ValueCells(value) {
  var input = $("<input type='text' class='form-control form-control-sm'>")
    .val(value.value)
    .prop("readonly", !metadata.can_edit)
    .toggleClass("is-invalid", !!value.error)
    // "change" also comes from choosing a suggestion
    .on("input change", function () {
      value.value = this.value;
    });
  if (metadata.can_edit && HasSuggestions(value.key)) {
    AttachSuggestions(input, function () {
      return SuggestedValues(value.key, SuggestionContext(value));
    });
  }
  var cells = [
    $("<td>").append(input, $("<div class='invalid-feedback'>").text(value.error)),
    $("<td>"),
  ];
  if (metadata.can_edit) {
    cells[1].append(
      $("<button type='button' class='btn btn-link btn-sm text-danger' title='Remove'>")
        .text("×")
        .on("click", function () {
          state.values.splice(state.values.indexOf(value), 1);
          Render();
        })
    );
  }
  return cells;
}

function RenderValues() {
  var globals = $("#GlobalTable tbody").empty();
  var columns = $("#ColumnTable tbody").empty();
  state.values.forEach(function (value) {
    if (value.substance === null) {
      globals.append($("<tr>").append($("<td>").text(FieldLabel(value.key)), ValueCells(value)));
    } else {
      columns.append(
        $("<tr>").append(
          $("<td>").text(value.substance + " / " + value.variable),
          $("<td>").text(FieldLabel(value.key)),
          ValueCells(value)
        )
      );
    }
  });
  if (!globals.children().length) {
    globals.append($("<tr>").append($("<td colspan='3' class='text-muted'>").text("No values")));
  }
  if (!columns.children().length) {
    columns.append($("<tr>").append($("<td colspan='4' class='text-muted'>").text("No values")));
  }
}

function GlobalQaBlocks() {
  return state.qa_blocks.filter(function (block) {
    return block.substance === null;
  });
}

// The number of a QA block in the NAS file, as the export numbers them: global
// blocks QA1, QA2... in their order; an override the number of its global block; a
// column's own blocks the numbers after the global ones
function QaBlockNumber(block) {
  var globals = GlobalQaBlocks();
  if (block.substance === null) return globals.indexOf(block) + 1;
  if (block.parent) return globals.indexOf(block.parent) + 1;
  var number = globals.length;
  for (var i = 0; i < state.qa_blocks.length; i++) {
    var other = state.qa_blocks[i];
    if (other.substance === block.substance && other.variable === block.variable && !other.parent) number++;
    if (other === block) break;
  }
  return number;
}

function QaBlockLabel(block) {
  var label = "QA" + QaBlockNumber(block);
  if (block.substance === null) return label;
  return label + " of " + block.substance + " / " + block.variable + (block.parent ? " (overrides)" : "");
}

// For a column block: its own block, or overriding a global block for the column
// (only the fields it changes, e.g. the bias of the component)
function QaParentSelect(block) {
  var globals = GlobalQaBlocks();
  var select = $("<select class='form-select form-select-sm w-auto'>")
    .prop("disabled", !metadata.can_edit)
    .append($("<option value=''>").text("Own block of the column"));
  globals.forEach(function (global, index) {
    var text = "Overrides QA" + (index + 1) + (global.values.qm_id ? " (" + global.values.qm_id + ")" : "");
    select.append($("<option>").val(index).text(text));
  });
  select.val(block.parent ? String(globals.indexOf(block.parent)) : "").on("change", function () {
    block.parent = this.value === "" ? null : globals[Number(this.value)];
    Render();
  });
  return select;
}

function QaScopeSelect(block) {
  var select = $("<select class='form-select form-select-sm w-auto'>")
    .prop("disabled", !metadata.can_edit)
    .append($("<option value=''>").text("Whole dataset"));
  var selected = "";
  metadata.columns.forEach(function (column, index) {
    select.append($("<option>").val(index).text(column.substance + " / " + column.variable));
    if (column.substance === block.substance && column.variable === block.variable) {
      selected = String(index);
    }
  });
  select.val(selected).on("change", function () {
    var column = metadata.columns[this.value];
    var wasGlobal = block.substance === null;
    block.substance = column ? column.substance : null;
    block.variable = column ? column.variable : null;
    if (!column) block.parent = null;
    // A global block becoming a column block: its overrides go with it
    if (wasGlobal && column) RemoveOverridesOf(block);
    Render();
  });
  return select;
}

function QaFieldInput(block, field) {
  var input = $("<input type='text' class='form-control form-control-sm'>")
    .val(block.values[field.key] || "")
    .prop("readonly", !metadata.can_edit)
    .toggleClass("is-invalid", !!block.errors[field.key])
    .on("input change", function () {
      block.values[field.key] = this.value;
    });
  if (metadata.can_edit && HasSuggestions(field.key)) {
    AttachSuggestions(input, function () {
      return SuggestedValues(field.key, SuggestionContext(block));
    });
  }
  return $("<td>").append(
    input,
    $("<div class='invalid-feedback'>").text(block.errors[field.key] || "")
  );
}

function RenderQaBlocks() {
  var container = $("#QaBlocks").empty();
  state.qa_blocks.forEach(function (block, index) {
    var header = $("<div class='d-flex flex-wrap gap-2 align-items-center mb-2'>").append(
      $("<strong>").text(QaBlockLabel(block)),
      QaScopeSelect(block),
      block.substance === null ? null : QaParentSelect(block)
    );
    if (metadata.can_edit) {
      header.append(
        $("<button type='button' class='btn btn-link btn-sm text-danger' title='Remove the QA block'>")
          .text("×")
          .on("click", function () {
            state.qa_blocks.splice(index, 1);
            RemoveOverridesOf(block);
            Render();
          })
      );
    }
    var rows = metadata.qa_fields.map(function (field) {
      return $("<tr>").append($("<td>").text(field.tag), QaFieldInput(block, field));
    });
    container.append(
      $("<div class='border rounded p-2 mb-2'>").append(
        header,
        block.error ? $("<div class='text-danger small mb-1'>").text(block.error) : null,
        $("<table class='table table-sm metadataTable mb-0'>").append($("<tbody>").append(rows))
      )
    );
  });
  if (!state.qa_blocks.length) {
    container.append($("<p class='text-muted'>").text("No QA blocks"));
  }
}

function AddQaBlock() {
  state.qa_blocks.push({ substance: null, variable: null, values: {}, parent: null, errors: {}, error: "" });
  Render();
}

// The overrides of a global block removed (or made a column block) go with it:
// alone they would be incomplete blocks
function RemoveOverridesOf(block) {
  state.qa_blocks = state.qa_blocks.filter(function (other) {
    return other.parent !== block;
  });
}

function IsSet(key, substance, variable) {
  return state.values.some(function (value) {
    return value.key === key && value.substance === substance && value.variable === variable;
  });
}

function RenderSelects() {
  var global = $("#GlobalFieldSelect").empty();
  metadata.fields.forEach(function (field) {
    if (field.global && !IsSet(field.key, null, null)) {
      global.append($("<option>").val(field.key).text(FieldLabel(field.key)));
    }
  });

  var columnSelect = $("#ColumnSelect");
  var selectedColumn = columnSelect.val();
  columnSelect.empty();
  metadata.columns.forEach(function (column, index) {
    columnSelect.append($("<option>").val(index).text(column.substance + " / " + column.variable));
  });
  if (selectedColumn) columnSelect.val(selectedColumn);

  var columnField = $("#ColumnFieldSelect");
  var selectedField = columnField.val();
  columnField.empty();
  metadata.fields.forEach(function (field) {
    if (field.column) columnField.append($("<option>").val(field.key).text(field.tag));
  });
  if (selectedField) columnField.val(selectedField);

  var copy = $("#CopyDatasetSelect").empty();
  metadata.other_datasets.forEach(function (dataset) {
    copy.append($("<option>").val(dataset.id).text(dataset.name));
  });
  if (!metadata.other_datasets.length) {
    copy.append($("<option value=''>").text("-- No other dataset --"));
  }
}

function AddValue(key, substance, variable) {
  if (IsSet(key, substance, variable)) return;
  state.values.push({ substance: substance, variable: variable, key: key, value: "", error: "" });
}

function AddGlobalField() {
  var key = $("#GlobalFieldSelect").val();
  if (!key) return;
  AddValue(key, null, null);
  Render();
}

// Add the fields a NAS file still needs (as of the last save), to fill in
function AddRequiredFields() {
  metadata.missing_keys.forEach(function (key) {
    AddValue(key, null, null);
  });
  Render();
}

function AddColumnField() {
  var column = metadata.columns[$("#ColumnSelect").val()];
  var key = $("#ColumnFieldSelect").val();
  if (!column || !key) return;
  AddValue(key, column.substance, column.variable);
  Render();
}

// Load the metadata of another dataset into the form (saved with "Save")
function CopyFromDataset() {
  var otherId = $("#CopyDatasetSelect").val();
  if (!otherId) return;
  $.ajax({
    url: "/Manage/GetDatasetMetadata?dataset_id=" + encodeURIComponent(otherId),
    type: "GET",
    dataType: "json",
    success: function (other) {
      var hasColumn = function (value) {
        return (
          value.substance === null ||
          metadata.columns.some(function (column) {
            return column.substance === value.substance && column.variable === value.variable;
          })
        );
      };
      state = StateFrom(other);
      state.values = state.values.filter(hasColumn);
      state.qa_blocks = state.qa_blocks.filter(hasColumn);
      Render();
      new CtlMessageRenderer(
        messageContainer,
        "info",
        "Copied from " + other.dataset.name + ". Check the values and save."
      );
    },
    error: function (jqXHR) {
      new CtlMessageRenderer(
        messageContainer,
        "error",
        AjaxErrorMessage(jqXHR, "Could not load the metadata of the other dataset")
      );
    },
  });
}

function SaveMetadata() {
  var payload = {
    dataset_id: Number(datasetId),
    values: state.values.map(function (value) {
      return {
        substance: value.substance,
        variable: value.variable,
        key: value.key,
        value: value.value,
      };
    }),
    qa_blocks: state.qa_blocks.map(function (block) {
      return {
        substance: block.substance,
        variable: block.variable,
        values: block.values,
        parent: block.parent ? state.qa_blocks.indexOf(block.parent) : null,
      };
    }),
    institution_id: state.institution_id,
    originator: state.originator,
    submitter: state.submitter,
  };
  $.ajax({
    url: "/Manage/SaveDatasetMetadata",
    type: "POST",
    contentType: "application/json",
    data: JSON.stringify(payload),
    dataType: "json",
    success: function (result) {
      SetMetadata(result);
      new CtlMessageRenderer(messageContainer, "success", result.message);
    },
    error: function (jqXHR) {
      var errors = (jqXHR.responseJSON && jqXHR.responseJSON.errors) || [];
      state.values.forEach(function (value) {
        value.error = "";
      });
      errors.forEach(function (error) {
        state.values[error.index].error = error.message;
      });
      state.qa_blocks.forEach(function (block) {
        block.errors = {};
        block.error = "";
      });
      ((jqXHR.responseJSON && jqXHR.responseJSON.qa_errors) || []).forEach(function (error) {
        var block = state.qa_blocks[error.index];
        if (error.key) block.errors[error.key] = error.message;
        else block.error = error.message;
      });
      Render();
      new CtlMessageRenderer(
        messageContainer,
        "error",
        AjaxErrorMessage(jqXHR, "Could not save the metadata")
      );
    },
  });
}
