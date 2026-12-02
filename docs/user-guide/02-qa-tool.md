# QA tool

The QA tool plots time series and lets you flag and comment their data points. The
page has the plot settings at the top, the **Actions** (flagging) on the right, the
plots below, and under the plots the details of the selected points.

## Choosing the time series

The **Time series** table lists what is plotted, one row per time series:

| Column | Meaning |
| --- | --- |
| Station | The station of the data |
| Dataset / Revision | The dataset, and its revision when there are several |
| Substance | The measured substance (e.g. `ethane`) |
| Variable | What is plotted: the concentration by default, or e.g. the peak area or retention time of a NAS level 0 file |
| Color | The color of the time series in the plots |

**Add** adds a row; the **×** at the end of a row removes it (the last remaining row
can't be removed). To change the order, drag a row by its number (⠇#1) and drop it
above or below another row: a line shows where it goes. The order matters for the
scatter plot, which pairs rows 1 and 2, 3 and 4... Each row keeps its color when it
moves. Then click **Load data**.
When you change the time series after loading, **Load data** turns orange: the plots
still show the time series loaded before, until you click it again.
Up to about four time series plot smoothly; many more make the browser slow.

Your selection is remembered for your next visit; its data is only loaded when you
click **Load data**. A link can also preselect time series, which is what the
**Quick start** page does: then the plots are rendered right away.

The plots ticked, the plot options, the **Selected points** options and the flag filter
are also remembered, in this browser.

## Plots

Choose the plots in the **Plots** box, below the time series. Once the data is loaded, ticking or unticking a
plot shows or removes it right away, without loading the data again; **Load data**
is only needed after changing the time series.

The legends name each time series by what differs between the time series plotted,
in the order of the rows: e.g. only the substances (`ethane`, `propane`) when they
all come from one dataset, only the datasets when they all show one substance, or
`dataset · substance · variable` when all differ. A scatter plot pair names what both
time series share once, then what differs: `propane · Peak area vs Retention time`.
Under the distribution plot, each part is on its own line. Long dataset names are
shortened in the middle (`CH0001G.2023010…CH01L_abc.lev2`).

- **Stack plot**: the values over time.
- **Scatter plot**: one time series against another. It takes the time series in
  pairs (1 vs 2, 3 vs 4...), so it needs an even number of them, and both time series
  of a pair must come from the same dataset. A pair can also be two variables of the
  same substance, e.g. the peak area against the concentration. When the time series
  don't allow it, the checkbox is greyed out; hover it to see why.
- **Precision and accuracy**: an extra stack plot of the precision and accuracy of the
  concentrations, instead of their values.
- **Distribution**: how the values of each time series are distributed, as violins or
  box plots (switch in the plot's toolbar). The tooltip gives the minimum, quartiles,
  median, mean and maximum. The toolbar can split each time series into periods shown
  next to each other: **Latest year vs earlier**, or **At date...** (before / from a
  date you choose).

**Plot options**:

- **Separate y-axis per substance**: each substance gets its own y-axis. Different
  variables (e.g. a concentration and a peak area) always get separate axes.
- **Invert rendering order**: draws the first time series on top.
- **Hide tooltips**: no tooltips when hovering the points.
- **Same year overlay**: splits the stack plot into one series per year, on a common
  January to December axis, to compare the seasons of several years. The distribution
  plot is then split per year too.

## Navigating the plots

- **Zoom**: drag over an area with the mouse, or hold <kbd>Ctrl</kbd> and use the mouse
  wheel. **Reset zoom** in the plot's toolbar goes back to the full view. The zoom is
  kept when the plots are drawn again, e.g. after flagging; loading the data or
  switching **Same year overlay** goes back to the full view.
- **Pan**: hold <kbd>Shift</kbd> and drag.
- **Time range** (stack plot): the buttons **1m**, **3m**, **6m**, **1y** and **All**
  show the last month(s) or year of the data, or everything.
- **Download PNG** saves the plot as an image.
- **Tooltips**: hovering a point shows its date, value, flags and comments. In the
  scatter plot it shows the values, flags and comments of both time series.

## Point markers

The marker of a point shows its highest flag:

| Marker | Meaning |
| --- | --- |
| Small dot, in the color of the time series | Valid, no flag |
| Small grey dot | Below the detection limit (flag 147 or 458), valid |
| Orange triangle | Valid with another flag, e.g. local event (559) or sampling period (653, 654) |
| Grey cross | Invalid (flag 999) |
| Large circle | The point is selected |

The **Flag filter** (in the **Selected points** box) chooses which points are shown:

- **All**: every point, whatever its flags.
- **Valid**: points whose flags are all valid according to EBAS (no flag, or only flags
  like 147 or 559). One invalid or missing flag hides the point.
- **Local events**, **Sampling period**, **Secondary standard gas measurement**, **Below
  detection limit**: points whose highest flag is that one.
- **Show: Calibration runs**: only the calibration runs (the points below).
- **Hide: Calibration runs**: every point except calibration runs, i.e. points with
  flag 683 (calibration), 685 (secondary standard gas) or 980 (missing due to
  calibration), whatever their other flags.

With a filter showing only one kind of flag (**Local events**, **Sampling period**,
**Secondary standard gas measurement**, **Below detection limit**, **Show: Calibration
runs**), the markers don't show that flag, as all the points have it: a point with
only that flag is drawn like an unflagged one, in the color of its time series, and a
point with other flags too is drawn by those (e.g. a calibration run also flagged
invalid is drawn as invalid). The tooltip still gives each point's flags.

Changing the filter redraws the plots right away, without loading the data again.

## Selecting points

Click a point to select it. Hold <kbd>Ctrl</kbd> (<kbd>Cmd</kbd> or <kbd>Ctrl</kbd> on
macOS) or <kbd>Shift</kbd> while clicking to add points to the selection. The selection
is shared across the plots.

When up to 5 points are selected, the area below the plots shows for each one:

- **Details** (option **Show details**): its flags and comments, with who set them.
  The flags and comments you can delete have a **×** (see **Removing a flag** and
  **Comments** below).
- **Footprint** (option **Show footprint**): where the air came from, for the day of the
  point. The footprints are computed by
  [Sabine Eckhardt](https://folk.nilu.no/~sabine/) at NILU and fetched from there; they
  are available daily, and not for every station. They are found by the EBAS station
  code (e.g. CH0001G): either the station's code, or the station's GAW id (from its
  metadata, see Manage > Stations) looked up in the EBAS station list.

## Flagging

Flags are the EBAS flag codes. The QA tool offers:

| Flag | Meaning |
| --- | --- |
| 147 | Below detection limit, valid |
| 559 | Local event (unspecified contamination or local influence), valid |
| 653 | Sampling period shorter than normal, valid |
| 654 | Sampling period longer than normal, valid |
| 999 | Invalid (missing measurement) |

A point without flags is valid (000 in the exported files): to make a flagged point
valid again, remove its flags (see **Removing a flag**).

Hovering an entry of the flag list shows the full EBAS description. Flagging needs the
**Flag** right on the station, and the dataset must not be locked.

### Flag selected points

1. Select the points in the plots.
2. Click **Flag selected points** (Actions box).
3. Choose the flag. With **Flag all substances of the same date / time**, the flag is
   set on all substances of the dataset at the times of the selected points.
4. Optionally, click **Optional: Set a comment** and enter a comment, saved on all the
   selected points.
5. Click **Set flags**.

The plots and the selected points panel then show the new flags.

### Flag date range

**Flag date range** flags all points of a period, without selecting them one by one:

1. Choose the dataset and the substance, or check **Flag all substances**. The first
   plotted time series is preselected; a red note warns when the chosen one is not
   plotted.
2. Enter the start and end: the day in the calendar, and optionally the time as
   `HH:mm` or `HH:mm:ss` (UTC). The start is included, the end is not: an end at
   `13:00` flags the points up to 12:59:59. Without time, the range covers the
   whole days, the end day included.

   Or zoom the **Stack plot** to the period and click **Use the time range shown in the
   plot**: it fills in the start and end, to the second, so that every point shown is
   flagged. (With **Same year overlay**, the stack plot shows one year for all years:
   the **Precision and accuracy** plot is used instead, if shown.)
3. Choose the flag and, optionally, a comment.
4. Click **Set flags**.

### Removing a flag

Click **×** next to the flag in the details of the selected point, then confirm. You
can remove your own flags with the **Flag** right, and anyone's with the **Delete**
right. A comment "Flag … removed" is added to the point, so the change stays
traceable.

## Comments

Right-click a point in a plot to open **Add a comment**. In the scatter plot, a point
is two data points: choose the time series the comment is for in **Series**. The
existing comments are shown; **Save comment** adds yours. Adding comments needs the
**QA** right, and the dataset must not be locked.

Click **×** next to a comment in the details of the selected point and confirm to
delete it. You can always delete your own comments, and anyone's with the **Delete**
right. A locked dataset must be unlocked first.

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| <kbd>f</kbd> | Show / hide the footprints of the selected points |
| <kbd>h</kbd> | Show / hide the tooltips on the plots |
| <kbd>p</kbd> | Show / hide the details of the selected points |

The shortcuts don't apply while typing in a text field.
