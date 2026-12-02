# Quick start and export

## Quick start

The **Quick start** page lists predefined pairs of substances that are useful to check
against each other, e.g. ethane vs propane or n-butane vs n-pentane.

1. Choose the station and dataset to check in the table at the top. The pairs shown
   are those whose substances are both in the dataset.
2. Optionally, click **Change** next to **Reference station** to choose a reference
   dataset. It is recommended to compare your data not only with other stations, but
   also with your own dataset of the previous year: a change of the slope in the
   scatter plot is then visible at once.
3. Click a pair. The QA tool opens with the two substances of your dataset, and the
   same two substances of the reference dataset, and renders the plots.

When you are done with a pair, go back to **Quick start** and click the next one. The
chosen dataset and reference are remembered.

## Export

The **Export** page downloads a dataset as a file, with all its flags (also those set
for all substances or on a date range) and its values.

1. Choose the dataset.
2. Choose the format:
    - **CSV**: the format described in the **Import** tab, so it can be imported
      again. It is named `[station]_[start date]_[revision date].csv`.
    - **NASA AMES**: an EBAS NAS file, with the metadata of the dataset in its header.
3. Click **Export data**.

Exporting needs the **QA** right on the station.

What the file holds:

- **CSV**: every variable of the dataset: the concentrations and their uncertainties,
  and e.g. the peak areas, retention times and instrument columns (status, dilution
  factor...) of level 0 data (see the column names in the **Import** tab).
- **NASA AMES**: a dataset imported from a level 0 file (or with peak areas... but no
  concentrations) is written at level 0: peak areas, widths, retention times,
  calibration concentrations and the instrument variables. Any other dataset is
  written with its concentrations and their uncertainties; its substances without
  concentration are left out.

### Values flagged invalid

A value flagged invalid (flag 900 or 999, set in the QA tool or by the imported file)
is still kept by the QA tool, shown as an invalid point (grey cross). The exports
differ:

- **CSV**: the value is written as it is, with its flags, so importing the file again
  (or into another dataset) keeps it. Only values that are really missing are written
  as 9s (e.g. `99`), flagged 999.
- **NASA AMES**: the value is written as **missing** (the missing value code, e.g.
  `99999.9`), as EBAS expects: an invalid value must not be used. Removing the flag
  brings the value back in the next export.

### Metadata of NAS files

For a NAS file, the tool first checks the metadata. If fields that a NAS file needs are
missing, it lists them: **Edit the metadata** opens the metadata page of the dataset
(see the **Manage** tab), **Export anyway** downloads the file as it is, but the EBAS
tools won't be able to read it.
