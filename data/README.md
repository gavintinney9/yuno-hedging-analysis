# Data

Put the exercise workbook here as `Hedging-Exercise-Oct-2026.xlsx`.

It isn't included in the repo because it's the employer's exercise file. The scripts read
two sheets from it:

- `NBP Forwards`: daily forward prices for each season (c/th)
- `NBP Outturn`: daily day-ahead outturn prices (c/th)

The exposure and inherited positions are set in `hedging.py` (`SEASONS`), copied from the
workbook.
