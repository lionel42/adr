// ------------------------------------------------------------------------------
// Holds all the javascript for the People page (persons and institutions).
// The person form can be filled from orcid.org, the institution form from the
// Research Organization Registry (ror.org). Both public APIs allow requests
// from the browser.
// ------------------------------------------------------------------------------

var messageContainer = "#MessageContainer";
var peopleData = undefined;
// Person being edited ({} for a new one) and whether it is the user's own
var editedPerson = undefined;
var editedPersonIsMe = false;
var editedInstitution = undefined;
// Reopen the person dialog after creating an institution from it
var returnToPersonDialog = false;
var savedInstitutionId = undefined;
// Number of the latest orcid.org and ror.org lookups: a slower reply to an
// earlier lookup (or one from a dialog since reopened) is ignored
var orcidLookup = 0;
var rorLookup = 0;

$(function () {
  LoadPeople();
  SetupLabCodeSuggestions();
  $("#PersonOrcid").on("change", FillPersonFromOrcid);
  $("#RorSearch").on("keydown", function (event) {
    if (event.key === "Enter") SearchRor();
  });
});

function ShowError(jqXHR, fallback) {
  new CtlMessageRenderer(messageContainer, "error", AjaxErrorMessage(jqXHR, fallback));
}

function LoadPeople(callback) {
  $.ajax({
    url: "/People/GetData",
    type: "GET",
    dataType: "json",
    success: function (result) {
      peopleData = result;
      RenderPeople();
      if (callback) callback();
    },
    error: function (jqXHR) {
      ShowError(jqXHR, "Could not load the persons and institutions");
    },
  });
}

function FindById(list, id) {
  return list.find(function (item) {
    return item.id === id;
  });
}

// Edit/Delete buttons, or a read-only mark saying whom to ask
function ActionButtons(item, onEdit, onDelete, readOnlyHint) {
  var cell = $("<td class='text-nowrap'>");
  if (item.can_edit) {
    cell.append(
      $("<button type='button' class='btn btn-link btn-sm'>").text("Edit").on("click", onEdit),
      $("<button type='button' class='btn btn-link btn-sm text-danger'>").text("Delete").on("click", onDelete)
    );
  } else {
    cell.append(
      $("<span class='text-muted small readOnlyMark'>")
        .attr("title", readOnlyHint + " " + ContactAdminText())
        .append($("<i class='bi bi-lock-fill'>"), " read-only")
    );
  }
  return cell;
}

function RenderPeople() {
  var me = peopleData.me;
  var myPerson = me.person_id ? FindById(peopleData.persons, me.person_id) : undefined;
  var details = $("#MyDetails").empty();
  if (myPerson) {
    details.append(
      $("<p>").append(
        document.createTextNode(myPerson.first_name + " " + myPerson.last_name),
        myPerson.institution ? document.createTextNode(" (" + myPerson.institution + ")") : "",
        " ",
        $("<button type='button' class='btn btn-outline-primary btn-sm'>")
          .text("Edit my details")
          .on("click", function () {
            OpenPersonDialog(myPerson);
          })
      )
    );
  } else {
    details.append(
      $("<p>").append(
        "Your name, email, ORCID and institution, to name you as originator or submitter of datasets. ",
        $("<button type='button' class='btn btn-primary btn-sm'>")
          .text("Add my details")
          .on("click", function () {
            OpenPersonDialog(undefined, true);
          })
      )
    );
  }

  var persons = $("#PersonsTable tbody").empty();
  peopleData.persons.forEach(function (person) {
    persons.append(
      $("<tr>").append(
        $("<td>").text(person.last_name + ", " + person.first_name),
        $("<td>").text(person.email || ""),
        $("<td>").append(
          person.orcid
            ? $("<a target='_blank' rel='noopener'>")
                .attr("href", "https://orcid.org/" + person.orcid)
                .text(person.orcid)
            : ""
        ),
        $("<td>").text(person.institution || ""),
        $("<td>").text(person.username || ""),
        ActionButtons(
          person,
          function () {
            OpenPersonDialog(person);
          },
          function () {
            DeleteItem("/People/DeletePerson", person.id, person.first_name + " " + person.last_name);
          },
          person.institution
            ? "To change this person, ask the admins of " + person.institution + " (Institutions tab)."
            : "Only the person, whoever added them, or an administrator can change this person."
        )
      )
    );
  });

  var usernames = {};
  peopleData.users.forEach(function (user) {
    usernames[user.id] = user.username;
  });
  var institutions = $("#InstitutionsTable tbody").empty();
  peopleData.institutions.forEach(function (institution) {
    institutions.append(
      $("<tr>").append(
        $("<td>").text(institution.name),
        $("<td>").text(institution.acronym || ""),
        $("<td>").text(institution.unit || ""),
        $("<td>").text(institution.lab_code || ""),
        $("<td>").text(institution.city || ""),
        $("<td>").text(institution.country || ""),
        $("<td>").text(
          institution.admins
            .map(function (id) {
              return usernames[id];
            })
            .join(", ")
        ),
        ActionButtons(
          institution,
          function () {
            OpenInstitutionDialog(institution);
          },
          function () {
            DeleteItem("/People/DeleteInstitution", institution.id, institution.label);
          },
          "To change this institution, ask its admins."
        )
      )
    );
  });
}

function DeleteItem(url, id, label) {
  ConfirmDialog({
    title: "Delete",
    message: "Delete " + label + "?",
    confirmText: "Delete",
  }).then(function (confirmed) {
    if (confirmed) DeleteRequest(url, id, label);
  });
}

function DeleteRequest(url, id, label) {
  $.ajax({
    url: url + "?id=" + encodeURIComponent(id),
    type: "DELETE",
    success: function (result) {
      new CtlMessageRenderer(messageContainer, "success", result.message);
      LoadPeople();
    },
    error: function (jqXHR) {
      ShowError(jqXHR, "Could not delete " + label);
    },
  });
}

function PostJson(url, payload, success, fallback) {
  $.ajax({
    url: url,
    type: "POST",
    contentType: "application/json",
    data: JSON.stringify(payload),
    dataType: "json",
    success: success,
    error: function (jqXHR) {
      ShowError(jqXHR, fallback);
    },
  });
}

// --- Persons

function RenderInstitutionOptions(selectedId) {
  var select = $("#PersonInstitution").empty();
  select.append($("<option value=''>").text("-- No institution --"));
  peopleData.institutions.forEach(function (institution) {
    select.append($("<option>").val(institution.id).text(institution.label));
  });
  select.val(selectedId ? String(selectedId) : "");
}

function OpenPersonDialog(person, isMe) {
  editedPerson = person || {};
  editedPersonIsMe = !!isMe || (person !== undefined && person.id === peopleData.me.person_id);
  $("#PersonDialogTitle").text(
    editedPersonIsMe ? "My details" : person ? "Edit person" : "Add person"
  );
  $("#PersonOrcid").val(editedPerson.orcid || "");
  $("#PersonFirstName").val(editedPerson.first_name || "");
  $("#PersonLastName").val(editedPerson.last_name || "");
  $("#PersonEmail").val(editedPerson.email || "");
  orcidLookup++;
  $("#PersonOrcidStatus").text("Enter an ORCID to fill in the form from orcid.org.");
  $("#PersonInstitutionHint").empty();
  RenderInstitutionOptions(editedPerson.institution_id);
  ShowDialog("PersonDialog");
}

function SavePerson() {
  var payload = {
    id: editedPerson.id || null,
    first_name: $("#PersonFirstName").val(),
    last_name: $("#PersonLastName").val(),
    email: $("#PersonEmail").val(),
    orcid: NormalizeOrcid($("#PersonOrcid").val()) || $("#PersonOrcid").val(),
    institution_id: $("#PersonInstitution").val() ? Number($("#PersonInstitution").val()) : null,
    is_me: editedPersonIsMe,
  };
  PostJson(
    "/People/SavePerson",
    payload,
    function (result) {
      HideDialog("PersonDialog");
      new CtlMessageRenderer(messageContainer, "success", result.message);
      LoadPeople();
    },
    "Could not save the person"
  );
}

// "https://orcid.org/0000-0002-1825-0097" or "0000-0002-1825-0097" -> "0000-0002-1825-0097"
function NormalizeOrcid(text) {
  var match = /(\d{4}-\d{4}-\d{4}-\d{3}[\dX])/i.exec(text || "");
  return match ? match[1].toUpperCase() : null;
}

function CountryName(code) {
  try {
    return new Intl.DisplayNames(["en"], { type: "region" }).of(code);
  } catch (e) {
    return code;
  }
}

function SameText(a, b) {
  return (a || "").trim().toLowerCase() === (b || "").trim().toLowerCase();
}

function FillPersonFromOrcid() {
  var orcid = NormalizeOrcid($("#PersonOrcid").val());
  var status = $("#PersonOrcidStatus");
  var lookup = ++orcidLookup;
  var isLatest = function () {
    return lookup === orcidLookup;
  };
  if (!orcid) {
    if ($("#PersonOrcid").val()) status.text("This is not an ORCID (0000-0000-0000-0000).");
    return;
  }
  $("#PersonOrcid").val(orcid);
  status.text("Loading from orcid.org...");

  fetch("https://pub.orcid.org/v3.0/" + orcid + "/record", {
    headers: { Accept: "application/json" },
  })
    .then(function (response) {
      if (!response.ok) throw "ORCID " + orcid + " not found on orcid.org.";
      return response.json();
    })
    .then(function (record) {
      if (!isLatest()) return;
      var person = record.person || {};
      var name = person.name || {};
      if (name["given-names"]) $("#PersonFirstName").val(name["given-names"].value);
      if (name["family-name"]) $("#PersonLastName").val(name["family-name"].value);
      var emails = (person.emails && person.emails.email) || [];
      if (emails.length) $("#PersonEmail").val(emails[0].email);

      var employment = CurrentEmployment(record);
      status.text(
        "Filled in from orcid.org" +
          (emails.length ? "." : " (the email is not public, enter it yourself).")
      );
      if (employment) SelectEmploymentInstitution(employment);
    })
    .catch(function (e) {
      if (isLatest()) status.text(typeof e === "string" ? e : "Could not reach orcid.org.");
    });
}

// The current employment of an ORCID record (no end date), if any
function CurrentEmployment(record) {
  var groups =
    (record["activities-summary"] &&
      record["activities-summary"].employments &&
      record["activities-summary"].employments["affiliation-group"]) ||
    [];
  for (var i = 0; i < groups.length; i++) {
    var summaries = groups[i].summaries || [];
    for (var j = 0; j < summaries.length; j++) {
      var employment = summaries[j]["employment-summary"];
      if (employment && !employment["end-date"]) return employment;
    }
  }
  return undefined;
}

// Select the institution of an ORCID employment, or offer to create it
function SelectEmploymentInstitution(employment) {
  var organization = employment.organization || {};
  var unit = employment["department-name"] || "";
  var match = peopleData.institutions.find(function (institution) {
    return SameText(institution.name, organization.name) && SameText(institution.unit, unit);
  });
  var hint = $("#PersonInstitutionHint").empty();
  if (match) {
    $("#PersonInstitution").val(String(match.id));
    return;
  }
  var address = organization.address || {};
  var disambiguated = organization["disambiguated-organization"] || {};
  var rorId =
    disambiguated["disambiguation-source"] === "ROR"
      ? disambiguated["disambiguated-organization-identifier"]
      : "";
  var label = organization.name + (unit ? " / " + unit : "");
  hint.append(
    document.createTextNode("Current employer on ORCID: " + label + " (not in the list). "),
    $("<a href='#'>")
      .text("Create it")
      .on("click", function (event) {
        event.preventDefault();
        returnToPersonDialog = true;
        HideDialog("PersonDialog", function () {
          OpenInstitutionDialog(undefined, {
            name: organization.name,
            unit: unit,
            city: address.city,
            country: address.country ? CountryName(address.country) : "",
            ror_id: rorId,
          });
        });
      })
  );
}

function NewInstitutionFromPerson() {
  returnToPersonDialog = true;
  HideDialog("PersonDialog", function () {
    OpenInstitutionDialog();
  });
}

// --- Institutions

var institutionInputs = {
  name: "#InstitutionName",
  acronym: "#InstitutionAcronym",
  unit: "#InstitutionUnit",
  address_line1: "#InstitutionAddress1",
  address_line2: "#InstitutionAddress2",
  zip: "#InstitutionZip",
  city: "#InstitutionCity",
  country: "#InstitutionCountry",
  lab_code: "#InstitutionLabCode",
  ror_id: "#InstitutionRorId",
};

function OpenInstitutionDialog(institution, prefill) {
  editedInstitution = institution || {};
  var values = institution || prefill || {};
  $("#InstitutionDialogTitle").text(institution ? "Edit institution" : "Add institution");
  Object.keys(institutionInputs).forEach(function (field) {
    $(institutionInputs[field]).val(values[field] || "");
  });
  $("#RorSearch").val(prefill && prefill.ror_id ? prefill.ror_id : "");
  rorLookup++;
  $("#RorResults").empty();

  // Admins can only be changed on an existing institution (the creator is its admin)
  var admins = $("#InstitutionAdmins").empty();
  $("#InstitutionAdminsGroup").toggle(!!institution);
  if (institution) {
    peopleData.users.forEach(function (user) {
      var id = "InstitutionAdmin" + user.id;
      admins.append(
        $("<div class='form-check form-check-inline'>").append(
          $("<input type='checkbox' class='form-check-input'>")
            .attr("id", id)
            .val(user.id)
            .prop("checked", institution.admins.indexOf(user.id) >= 0),
          $("<label class='form-check-label'>").attr("for", id).text(user.username)
        )
      );
    });
  }
  ShowDialog("InstitutionDialog");
}

$(function () {
  // Closing the institution dialog (saved or not) goes back to the person
  document.getElementById("InstitutionDialog").addEventListener("hidden.bs.modal", function () {
    var institutionId = savedInstitutionId;
    savedInstitutionId = undefined;
    if (!returnToPersonDialog) return;
    returnToPersonDialog = false;
    RenderInstitutionOptions(institutionId || $("#PersonInstitution").val());
    $("#PersonInstitutionHint").empty();
    ShowDialog("PersonDialog");
  });
});

function SaveInstitution() {
  var payload = { id: editedInstitution.id || null };
  Object.keys(institutionInputs).forEach(function (field) {
    payload[field] = $(institutionInputs[field]).val();
  });
  if (editedInstitution.id) {
    payload.admins = $("#InstitutionAdmins input:checked")
      .map(function () {
        return Number(this.value);
      })
      .get();
  }
  PostJson(
    "/People/SaveInstitution",
    payload,
    function (result) {
      new CtlMessageRenderer(messageContainer, "success", result.message);
      savedInstitutionId = result.id;
      LoadPeople(function () {
        HideDialog("InstitutionDialog");
      });
    },
    "Could not save the institution"
  );
}

// The EBAS laboratories as suggestions for the lab code; choosing one fills the form
var ebasOrganizations = [];

function SetupLabCodeSuggestions() {
  $.ajax({
    url: "/People/EbasOrganizations",
    type: "GET",
    dataType: "json",
    success: function (result) {
      ebasOrganizations = result.map(function (org) {
        var name = [org.name, org.unit].filter(Boolean).join(" / ");
        return {
          label: org.lab_code + " - " + name + (org.city ? ", " + org.city : ""),
          value: org.lab_code,
          org: org,
        };
      });
    },
  });
  AttachSuggestions(
    "#InstitutionLabCode",
    function () {
      return ebasOrganizations;
    },
    function (item) {
      Object.keys(institutionInputs).forEach(function (field) {
        if (item.org[field]) $(institutionInputs[field]).val(item.org[field]);
      });
    }
  );
}

function RorName(item, type) {
  var name = (item.names || []).find(function (n) {
    return n.types.indexOf(type) >= 0;
  });
  return name ? name.value : "";
}

function FillInstitutionFromRor(item) {
  var location = (item.locations && item.locations[0] && item.locations[0].geonames_details) || {};
  $("#InstitutionName").val(RorName(item, "ror_display"));
  $("#InstitutionAcronym").val(RorName(item, "acronym"));
  $("#InstitutionCity").val(location.name || "");
  $("#InstitutionCountry").val(location.country_name || "");
  $("#InstitutionRorId").val(item.id);
  $("#RorResults").empty();
}

function SearchRor() {
  var query = $("#RorSearch").val().trim();
  var results = $("#RorResults").empty();
  var lookup = ++rorLookup;
  var isLatest = function () {
    return lookup === rorLookup;
  };
  if (!query) return;

  // A ROR id (https://ror.org/02x681a42 or 02x681a42) is fetched directly
  var id = /^(?:https?:\/\/ror\.org\/)?(0[a-z0-9]{8})$/i.exec(query);
  var url = id
    ? "https://api.ror.org/v2/organizations/" + id[1]
    : "https://api.ror.org/v2/organizations?query=" + encodeURIComponent(query);
  results.append($("<div class='list-group-item text-muted'>").text("Searching ror.org..."));

  fetch(url)
    .then(function (response) {
      if (!response.ok) throw "Nothing found on ror.org.";
      return response.json();
    })
    .then(function (data) {
      if (!isLatest()) return;
      var items = id ? [data] : (data.items || []).slice(0, 8);
      results.empty();
      if (!items.length) {
        results.append($("<div class='list-group-item text-muted'>").text("Nothing found on ror.org."));
      }
      items.forEach(function (item) {
        var location = (item.locations && item.locations[0] && item.locations[0].geonames_details) || {};
        results.append(
          $("<button type='button' class='list-group-item list-group-item-action'>")
            .text(
              RorName(item, "ror_display") +
                (location.name ? " (" + location.name + ", " + location.country_name + ")" : "")
            )
            .on("click", function () {
              FillInstitutionFromRor(item);
            })
        );
      });
    })
    .catch(function (e) {
      if (!isLatest()) return;
      results.empty().append(
        $("<div class='list-group-item text-muted'>").text(
          typeof e === "string" ? e : "Could not reach ror.org."
        )
      );
    });
}
