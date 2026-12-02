# Getting started

## What is the QA tool?

The Empa QA tool is a web application for the quality assurance of atmospheric
measurement data, mainly volatile organic compounds (VOCs) reported to
[EBAS](https://ebas.nilu.no/) within ACTRIS. With it you can:

- plot time series of one or several stations, as time series (stack plot), scatter
  plots and distributions,
- flag and comment data points, by clicking on them or for a whole date range,
- import your own data as CSV or NAS (NASA Ames) files,
- export the checked data, with its flags, as CSV or NAS files,
- edit the NAS metadata of datasets and stations (persons, institutions, instrument...).

## Getting an account

Access is restricted to registered users. Accounts are created by an administrator:
if you don't have one yet, or have trouble signing in, contact Empa. Contact
information is on the
[VOC Monitoring Europe](https://www.empa.ch/web/s503/voc-monitoring-europe) website.

## Signing in

Click **Sign in** at the top right and enter the username and password you were given (the username is not case-sensitive).
With **Remember me** you stay signed in for 30 days, otherwise for 12 hours. **Sign out**
signs you out on all your computers and browsers.

After the first sign-in, change your password: click your user name at the top right,
choose **Account**, and use **Change password**. A password has at least 10 characters.
Changing the password signs you out on your other computers and browsers.

## Rights

What you can do depends on the rights an administrator gave you, per station:

| Right | Allows |
| --- | --- |
| QA | viewing and exporting the station's data, adding comments |
| Import | importing datasets, editing the metadata of the station and its datasets |
| Flag | setting flags; deleting your own flags |
| Delete | locking and deleting datasets; deleting anyone's flags and comments |

Administrators have all rights on every station and manage the users. Your rights are
listed on your **Account** page. Pages and buttons you have no right for are hidden or
disabled, with a note telling you which administrators to contact.

## The menu

| Menu | What it is for |
| --- | --- |
| **Quick start** | Predefined pairs of substances, opened in the QA tool with one click |
| **QA tool** | Plotting, flagging and commenting data: the heart of the application |
| **Export** | Downloading a dataset as CSV or NAS file |
| **Import** | Uploading CSV or NAS files as new datasets, or to update datasets |
| **Manage** | Datasets (details, metadata, lock, delete), people, institutions, stations and users |

At the top right:

- the **gear** menu chooses the theme: automatic (follows your computer), light or dark,
- **Help** opens this guide,
- your **user name** opens your account page and signs you out.

## Dates and times

All dates and times in the QA tool are in UTC.

## Datasets

Data is organised in datasets. A dataset is one imported file: the data of one
station, from a start date, at a revision date. Its name is built from these, e.g.
`CH0005R_20230101_20240315`. Importing a file with the same station, start date and
revision date updates the dataset instead of creating a new one (see the **Import** tab).
