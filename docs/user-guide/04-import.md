# Import

The **Import** page uploads data as datasets, to check them in the QA tool or compare
them with other data, without going through the EBAS submission. It has a tab per file
format: **CSV** and **NAS**. Importing needs the **Import** right on the station.

## New dataset or update

The file name gives the station, start date and revision date of the dataset. When you
choose a file, the tool checks whether this dataset exists already:

- **Upload** (green): a new dataset is created.
- **Update existing dataset** (orange): the values of the existing dataset are replaced
  by those of the file. Flags and comments set in the QA tool are kept. To start from
  scratch without them, delete the dataset first (**Manage**).
- A file name in the wrong format is refused before uploading.

Use updates to add new data as it comes in: import the file again with the same start
and revision date, with the new data added.

Locked datasets can't be updated. Files can be at most 100 MB (unless your
administrator changed it).

## CSV files

### File name

`[station]_[start date]_[revision date].csv`, with dates as `YYYYMMDD`, e.g.
`CH0005R_20170101_20180831.csv`.

### Format

- Columns separated by semicolons (`;`).
- UTF-8 encoding (in Excel: save as *CSV UTF-8*).
- Lines before the header line are ignored (e.g. a description of the file). The
  header line is the first one starting with `Start`.
- The first two columns are `Start` and `End`, the start and end time of each
  measurement. For a measurement at a single time, leave `End` empty (but keep the
  column).
- Then, per substance, these columns:

| Column | |
| --- | --- |
| `[substance]-Value` | the measured value (concentration) |
| `[substance]-Precision` | optional |
| `[substance]-Accuracy` | optional |
| `[substance]-PeakArea` | optional, level 0 data |
| `[substance]-PeakWidth` | optional, level 0 data |
| `[substance]-RetentionTime` | optional, level 0 data |
| `[substance]-CalibrationConcentration` | optional, level 0 data |
| `[substance]-Flag` | optional, see below |

`-Value` can be left out (e.g. level 0 data, with peak areas only): the substance
then has no concentration, and its empty cells get no 999 flag.

- Optionally, columns of the instrument, after `End`: `status`, `dilution_factor`,
  `volume_sample`, `temperature`, `pressure`.

Empty cells of the level 0 and instrument columns are missing values (not 9s). The
part after the substance may also be in lower case (`ethane-value`,
`ethane-peakarea`). Substance names must not
contain an underscore (`_`), a semicolon (`;`) or a backtick (`` ` ``): use e.g.
`n-butane`, not `n_butane`. Any kind of data can be imported, also other quantities
than VOCs (e.g. `CO`, `NOx` or `wind-speed`).

Substance names keep their case as imported, and the case matters: `CO` and `Co`, or
`CCl4` and `ccl4`, are different substances. A dataset can't have two names that
differ only by case (in one file, or when re-importing into a dataset): use the same
spelling every time.

### Date format

Choose the date format of the `Start` and `End` columns in the **Date format** list
before uploading. Check it: the first entry, `%d.%m.%Y %H:%M:%S` (e.g.
`04.09.2018 14:30:00`), is selected by default. For a format that is not in the list,
type it in **custom format**, with the
[Python format codes](https://docs.python.org/3/library/datetime.html#strftime-and-strptime-format-codes)
(`%Y` year, `%m` month, `%d` day, `%H` hour, `%M` minute, `%S` second).

Files exported by the QA tool use `%Y-%m-%d %H:%M:%S` (e.g. `2018-09-04 14:30:00`).

### Flags

The flag cell holds the 3-digit EBAS flag codes, written next to each other when a
value has several:

| Flag cell | Meaning |
| --- | --- |
| `000` or empty | no flag |
| `147` | flag 147 |
| `147559` | flags 147 and 559 |
| `147559999` | flags 147, 559 and 999 |

An empty value gets the flag 999. A value flagged 900 or 999 is kept (the CSV export
writes such values as they are), except 9s (e.g. `9999`, `99.99`), which are read as
missing: the format of older files and of the NILU QA tool.
The older format, with one flag divided by 1000 (`0.147`), is still accepted.

### Examples

CO2 with a flag column and NOx, measured at single times:

```text
Start;End;CO2-Value;CO2-Flag;NOx-Value
2018-09-07 00:00:00;;415.2;000;42
2018-09-08 00:00:00;;416.8;559;45
2018-09-09 00:00:00;;414.9;000;37
```

Ethane with all optional columns, with start and end times:

```text
Start;End;ethane-Value;ethane-Precision;ethane-Accuracy;ethane-Flag
2018-09-07 00:00:00;2018-09-07 01:00:00;1.234;0.042;0.034;000
2018-09-07 01:00:00;2018-09-07 02:00:00;1.232;0.045;0.036;147
2018-09-07 02:00:00;2018-09-07 03:00:00;1.242;0.037;0.025;000
```

Both use the date format `%Y-%m-%d %H:%M:%S`.

## NAS files

NAS (NASA Ames) files are the EBAS submission format. Test your file with the
[EBAS submission tool](https://ebas-submit-tool.nilu.no/) before importing it.

- File name: the EBAS name, starting with `[station].[start date].[revision date]`,
  e.g. `CH0001G.20230101000000.20240315120000.online_gc.NMHC.air.1y.1h.CH01L_GCMS.CH01L_GCMS.lev2.nas`.
- The import can take a minute or two.
- All the content of the file is imported: the values and all variables (e.g. the peak
  areas and retention times of a level 0 file, which can be plotted with the
  **Variable** column of the QA tool), the flags, and the metadata of the header.
- The persons and the organization of the file are added to **Manage → People** and
  **Institutions** when they are not there yet. Station metadata that is not set yet is
  filled in from the file.
- Importing the file again replaces the metadata of the dataset.

To produce files for the QA tool from your own data, see the
[avoca documentation](https://avoca.readthedocs.io/en/latest/bindings/index.html).
