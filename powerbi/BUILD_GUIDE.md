# Power BI dashboard: how it is built

The dashboard replays the hedge month by month, as the desk would have seen it. Pick an
"as at" month and every page shows the position, value, trades and alerts at the end of
that month. Pick a strategy to switch between margin protection (chosen), value (tested)
and the standard ladder.

All numbers come from `export_powerbi.py`. Power BI only displays them, so the dashboard
can't disagree with the Python model or the presentation.

Built in Power BI Desktop. Four pages: Position, Value, Discipline, Alerts.

---

## Part 1: load the data, link the tables, apply the theme

### 1.1 Load the tables

Home > Get data > Text/CSV. Pick a file from `powerbi/data/`, then click Load (not
Transform). Repeat for all ten files:

| Table | What it holds |
|---|---|
| Strategy | The three strategies, with a sort order |
| Season | S24, W24, S25, W25, with exposure and inherited positions |
| Months | One row per month, Apr 2024 to Mar 2026 |
| As at | A copy of Months, used only for the "as at" slicer |
| Positions | Cover, target, WAP, market price, MtM and realised P&L by strategy, season and month |
| Trades | Every purchase: what the rules saw, model volume, booked volume, shadow ladder |
| Prices | Daily forward price for each season |
| Outturn | Daily day-ahead price |
| Price checks | Weekdays with no forward price, and whether each is a known closure |
| Simulation | Monte Carlo summary (10,000 futures) |

### 1.2 Check the data types

Go to Table view (the grid icon on the left). For each table, click a column header and
check the type in Column tools:

- `Month`, `Date`, `Trade date`, `Delivery start`, `Delivery end` should be Date.
- Everything ending in `%`, `th/d`, `c/th` or `EUR` should be Decimal number.
- `Month number`, `Season order`, `Strategy order`, `Purchases left`, `MtM days` should be
  Whole number.

Then set formats so tables read well:

- Columns ending in `%`: Percentage, 1 decimal place. In Simulation, use 2 decimal places
  (325 of 10,000 futures is 3.25%).
- Columns ending in `EUR`: Currency (€ Euro), 0 decimal places.

### 1.3 Sort orders

Without this, months sort alphabetically (Apr, Aug, Dec...).

- Months table: click `Month label`, Column tools > Sort by column > `Month number`.
- As at table: same again.
- Strategy table: click `Strategy`, sort by `Strategy order`.
- Season table: click `Season`, sort by `Season order`.

### 1.4 Relationships

Go to Model view (the third icon on the left). Power BI will have guessed some links by
matching column names. Some of its guesses are wrong.

Delete any line touching **As at** or **Simulation** (click the line, press Delete). These
two must stay unlinked:

- As at drives the "as at" slicer through measures. If it were linked, it would filter
  out every month except the one picked, and the trend charts would collapse to one point.
- Simulation has a "Rule 1 only" row that isn't in the Strategy table, and its numbers
  are a summary that shouldn't move with the slicers.

Then make sure these links exist. Every one is one-to-many, with single cross-filter
direction. To add a missing one, drag the column from the lookup table onto the matching
column in the other table.

| From (one side) | To (many side) |
|---|---|
| Strategy[Strategy] | Positions[Strategy], Trades[Strategy] |
| Season[Season] | Positions[Season], Trades[Season], Prices[Season] |
| Months[Month] | Positions[Month], Trades[Month], Prices[Month], Outturn[Month], Price checks[Month] |

Double-click a line to check it: Cardinality "Many to one" (or "One to many"),
Cross-filter direction "Single", and "Make this relationship active" ticked.

### 1.5 Theme

View > Themes (the dropdown arrow) > Browse for themes > `powerbi/yuno_theme.json`.
This applies the presentation colours: teal for margin, amber for value, grey for the
standard ladder, and Arial text.

### 1.6 A home for the measures

Home > Enter data. Name the table `Measures` and click Load. Measures go here, so they
are all in one place instead of spread across tables. After adding the first measure in
Part 2, delete the empty `Column1`. The table icon changes to a calculator.

### 1.7 Save

File > Save as > `powerbi/yuno_hedging_dashboard.pbix`.

---

## Part 2: measures

Right-click the Measures table > New measure, paste one measure, press Enter. Set the
format in Measure tools after each one.

How the "as at" logic works: the As at slicer isn't linked to anything, so each measure
reads the picked month with `[As at month]` and applies it itself.

- "As at" measures give one number for the end of the picked month.
- "Trend" measures show every month up to the picked month and blank after it, so the
  charts draw the history up to that point.

If nothing is picked, the as at month is the last month (Mar 2026), the whole story.

### 2.1 As at

```DAX
As at month = MAX ( 'As at'[Month] )
```

```DAX
As at label = "As at end of " & FORMAT ( [As at month], "mmm yyyy" )
```

```DAX
Month shown = IF ( MAX ( Months[Month] ) <= [As at month], 1 )
```

### 2.2 Position

```DAX
Hedge % (as at) =
VAR m = [As at month]
RETURN
    CALCULATE (
        DIVIDE ( SUM ( Positions[Hedged th/d] ), SUM ( Positions[Exposure th/d] ) ),
        REMOVEFILTERS ( Months ),
        Months[Month] = m
    )
```

```DAX
Target % (as at) =
VAR m = [As at month]
RETURN
    CALCULATE (
        DIVIDE (
            SUMX ( Positions, Positions[Target %] * Positions[Exposure th/d] ),
            SUM ( Positions[Exposure th/d] )
        ),
        REMOVEFILTERS ( Months ),
        Months[Month] = m
    )
```

```DAX
Open volume (as at) =
VAR m = [As at month]
RETURN
    CALCULATE ( SUM ( Positions[Open th/d] ), REMOVEFILTERS ( Months ), Months[Month] = m )
```

```DAX
WAP (as at) =
VAR m = [As at month]
RETURN
    CALCULATE (
        DIVIDE (
            SUMX ( Positions, Positions[WAP c/th] * Positions[Hedged th/d] ),
            SUM ( Positions[Hedged th/d] )
        ),
        REMOVEFILTERS ( Months ),
        Months[Month] = m
    )
```

```DAX
Market (as at) =
VAR m = [As at month]
RETURN
    CALCULATE ( AVERAGE ( Positions[Market c/th] ), REMOVEFILTERS ( Months ), Months[Month] = m )
```

```DAX
MtM (as at) =
VAR m = [As at month]
RETURN
    CALCULATE ( SUM ( Positions[MtM EUR] ), REMOVEFILTERS ( Months ), Months[Month] = m )
```

```DAX
Hedge % (trend) =
IF (
    MAX ( Months[Month] ) <= [As at month],
    DIVIDE ( SUM ( Positions[Hedged th/d] ), SUM ( Positions[Exposure th/d] ) )
)
```

```DAX
Target % (trend) =
IF (
    MAX ( Months[Month] ) <= [As at month],
    DIVIDE (
        SUMX ( Positions, Positions[Target %] * Positions[Exposure th/d] ),
        SUM ( Positions[Exposure th/d] )
    )
)
```

```DAX
Shadow ladder % (trend) =
IF (
    MAX ( Months[Month] ) <= [As at month],
    DIVIDE (
        SUMX ( Positions, Positions[Shadow ladder hedge %] * Positions[Exposure th/d] ),
        SUM ( Positions[Exposure th/d] )
    )
)
```

Formats: the `%` measures as Percentage, 1 decimal. Open volume as Whole number with
thousands separator. WAP and Market as Decimal, 2 places. MtM as Currency €, 0 decimals.

### 2.3 Value

```DAX
MtM (trend) =
IF ( MAX ( Months[Month] ) <= [As at month], SUM ( Positions[MtM EUR] ) )
```

```DAX
WAP (trend) =
IF (
    MAX ( Months[Month] ) <= [As at month],
    DIVIDE (
        SUMX ( Positions, Positions[WAP c/th] * Positions[Hedged th/d] ),
        SUM ( Positions[Hedged th/d] )
    )
)
```

```DAX
Market (trend) =
IF ( MAX ( Months[Month] ) <= [As at month], AVERAGE ( Positions[Market c/th] ) )
```

```DAX
Realised P&L to date =
VAR m = [As at month]
RETURN
    CALCULATE (
        SUM ( Positions[Realised P&L EUR] ),
        REMOVEFILTERS ( Months ),
        Months[Month] <= m
    )
```

```DAX
Saving vs ladder to date =
[Realised P&L to date]
    - CALCULATE ( [Realised P&L to date], Strategy[Strategy] = "Standard ladder" )
```

```DAX
Saving vs ladder (trend) =
VAR m = [As at month]
VAR cur = MAX ( Months[Month] )
VAR mine =
    CALCULATE (
        SUM ( Positions[Realised P&L EUR] ),
        REMOVEFILTERS ( Months ),
        Months[Month] <= cur
    )
VAR ladder =
    CALCULATE (
        SUM ( Positions[Realised P&L EUR] ),
        REMOVEFILTERS ( Months ),
        Months[Month] <= cur,
        Strategy[Strategy] = "Standard ladder"
    )
RETURN
    IF ( cur <= m, mine - ladder )
```

Check: with Mar 2026 picked, Saving vs ladder to date should show €88,847 for margin
protection and €289,540 for value. Those are the presentation's +€89k and +€290k.

### 2.4 Discipline

```DAX
Trade shown = IF ( MAX ( Trades[Month] ) <= [As at month], 1 )
```

```DAX
Booked (trend) =
IF ( MAX ( Months[Month] ) <= [As at month], SUM ( Trades[Booked th/d] ) )
```

```DAX
Shadow ladder (trend) =
IF ( MAX ( Months[Month] ) <= [As at month], SUM ( Trades[Shadow ladder th/d] ) )
```

```DAX
Purchases to date =
VAR m = [As at month]
RETURN
    CALCULATE (
        COUNTROWS ( Trades ),
        Trades[Booked th/d] > 0,
        REMOVEFILTERS ( Months ),
        Months[Month] <= m
    ) + 0
```

```DAX
Volume vs shadow ladder to date =
VAR m = [As at month]
RETURN
    CALCULATE (
        SUM ( Trades[Booked th/d] ) - SUM ( Trades[Shadow ladder th/d] ),
        REMOVEFILTERS ( Months ),
        Months[Month] <= m
    )
```

### 2.5 Alerts

First make two sliders: Modeling > New parameter > Numeric range.

| Name | Data type | Min | Max | Increment | Default |
|---|---|---|---|---|---|
| MtM limit | Decimal number | 1 | 10 | 0.5 | 5 |
| Ladder tolerance | Whole number | 1 | 10 | 1 | 5 |

Untick "Add slicer to this page" for now. The sliders go on the Alerts page in Part 3.
Each parameter creates a measure, `[MtM limit Value]` and `[Ladder tolerance Value]`.

MtM limit is in €m. Ladder tolerance is in percentage points. The defaults were chosen so
a few alerts fire. At 5 points, margin protection is behind the shadow ladder in 3
season-months and value in 16.

```DAX
MtM limit alerts =
VAR lim = [MtM limit Value] * 1000000
RETURN
    SUMX ( Positions, IF ( Positions[MtM EUR] < -lim, 1, 0 ) )
```

```DAX
Behind ladder alerts =
VAR tol = [Ladder tolerance Value] / 100
RETURN
    SUMX (
        Positions,
        IF (
            Positions[Market basis] = "Forward"
                && Positions[Hedge %] < Positions[Shadow ladder hedge %] - tol,
            1,
            0
        )
    )
```

```DAX
Band alerts =
SUMX (
    Positions,
    IF (
        Positions[Market basis] = "Outturn"
            && (
                Positions[Hedge %] < Positions[Band low %] - 0.0001
                    || Positions[Hedge %] > Positions[Band high %] + 0.0001
            ),
        1,
        0
    )
)
```

```DAX
Off-model trades =
SUMX ( Trades, IF ( ABS ( Trades[Booked th/d] - Trades[Model th/d] ) > 0.5, 1, 0 ) )
```

```DAX
Missing prices =
COUNTROWS ( FILTER ( 'Price checks', 'Price checks'[Explained] = "No" ) ) + 0
```

```DAX
Total alerts =
[MtM limit alerts] + [Behind ladder alerts] + [Band alerts] + [Off-model trades]
    + [Missing prices] + 0
```

```DAX
Alerts as at =
VAR m = [As at month]
RETURN
    CALCULATE ( [Total alerts], REMOVEFILTERS ( Months ), Months[Month] = m )
```

```DAX
Alerts to date =
VAR m = [As at month]
RETURN
    CALCULATE ( [Total alerts], REMOVEFILTERS ( Months ), Months[Month] <= m )
```

```DAX
Off-model trades to date =
VAR m = [As at month]
RETURN
    CALCULATE ( [Off-model trades], REMOVEFILTERS ( Months ), Months[Month] <= m ) + 0
```

What each alert means:

- MtM limit: a season's MtM is worse than minus the limit.
- Behind ladder: before delivery, cover is more than the tolerance below where the
  standard ladder would be. That's the rules buying too slowly.
- Band: during delivery, cover is outside the rule 2 band (70% to 90%).
- Off-model: the booked volume differs from what the model said to buy.
- Missing price: a weekday with no forward price that isn't a known closure.

The backtest books exactly what the model says and every gap in the forward data is a
known closure, so the last two show zero here. In live use they catch fat fingers and
broken data feeds.

---

## Part 3: pages

### Header (build once on Position, then copy)

- Text box with the page name.
- Card with `[As at label]`.
- Slicer on `As at[Month label]`. Format > Slicer settings > Style: Dropdown, Selection:
  Single select. Title it "As at (end of month)".
- Slicer on `Strategy[Strategy]`. Style: Tile, Single select. Pick Margin protection
  (chosen).

Copy both slicers and paste them on each new page. When Power BI asks, choose Sync, so
one pick changes every page.

### Page 1: Position

- Matrix: Rows `Season[Season]`. Values: Hedge % (as at), Target % (as at), Open volume
  (as at), WAP (as at), Market (as at), MtM (as at).
- Line chart: X-axis `Months[Month label]`. Y-axis: Hedge % (trend), Target % (trend),
  Shadow ladder % (trend). Small multiples: `Season[Season]`. In the Analytics pane, add
  constant lines at 0.7 and 0.9, labelled "Rule 2 band".
- Cards: Alerts as at, Saving vs ladder to date.

### Page 2: Value

- Line chart: X-axis `Months[Month label]`, Y-axis Saving vs ladder (trend), Legend
  `Strategy[Strategy]`. Select the Strategy slicer, then Format > Edit interactions, and
  set this chart to None. That way it always compares all three strategies.
- Stacked column chart: X-axis `Months[Month label]`, Y-axis MtM (trend), Legend
  `Season[Season]`.
- Line chart: X-axis `Months[Month label]`, Y-axis WAP (trend) and Market (trend), Small
  multiples `Season[Season]`.
- Cards: Realised P&L to date, Saving vs ladder to date.

### Page 3: Discipline

- Cards: Purchases to date, Off-model trades to date, Volume vs shadow ladder to date.
- Clustered column chart: X-axis `Months[Month label]`, Y-axis Booked (trend) and Shadow
  ladder (trend), Small multiples `Season[Season]`.
- Table: from Trades, Season, Trade date, Trade price c/th, Rule 1 price vs 60-day
  average %, Rule 1 multiplier, Rule 2 price rank, Target %, Model th/d, Booked th/d,
  Shadow ladder th/d, Hedge % after, WAP after c/th, Note. Filters pane: add Trade shown
  to this visual, set to "is 1".

### Page 4: Alerts

- Slicers for MtM limit and Ladder tolerance. Add each from its parameter table and set
  the style to Single value, which gives a slider.
- Cards: Alerts as at, Alerts to date.
- Matrix: Rows `Months[Month label]` then `Season[Season]`. Values: MtM limit alerts,
  Behind ladder alerts, Band alerts, Off-model trades, Missing prices, Total alerts.
  Filters pane: Month shown is 1. Conditional formatting > Background colour on each value,
  with rules: if value > 0, light red (#F4C7C3).
- Table: from Simulation, Strategy, Chance of costing over EUR 1m more, Worst 5% extra cost
  EUR, 1-in-20 extra cost EUR. Sort by Strategy order. This table isn't linked, so it
  doesn't move with the slicers.
- Text box: the alert definitions from section 2.5.

---

## Checks before sharing

Pick Mar 2026 and margin protection:

- Saving vs ladder to date: €88,847. Value shows €289,540.
- Realised P&L to date for the standard ladder: about −€16.20m.

Pick May 2024 and the standard ladder, then on Position look at W24:

- WAP (as at) 138.23 and MtM (as at) −€5,092,739. That's the hand check from the
  presentation (bought 2,400 th/d at WAP 138.225).
- Switch to margin protection: MtM −€5,087,391, because rule 1 bought 2,709 th/d that
  month instead of 2,400.
