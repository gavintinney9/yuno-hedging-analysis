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
- `Month label` (in Months and As at) must be Text. Power BI reads "Apr 2024" as a date
  and turns it into "01 April 2024". To fix it: Home > Transform data, click the Months
  query, click the small calendar icon on the `Month label` column header, choose Text,
  then click **Replace current**. Do the same in the As at query, then Home > Close &
  Apply.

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
    - CALCULATE (
        [Realised P&L to date],
        REMOVEFILTERS ( Strategy ),
        Positions[Strategy] = "Standard ladder"
    )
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
        REMOVEFILTERS ( Strategy ),
        Positions[Strategy] = "Standard ladder"
    )
RETURN
    IF ( cur <= m, mine - ladder )
```

The ladder part clears every strategy filter and then picks the standard ladder rows
directly, so it works whichever table the Strategy field in a chart comes from.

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

First make two sliders: Modeling > New parameter > Numeric range. In the dialog, untick
"Add slicer to this page". The sliders go on the Alerts page in Part 3. (If you've already
added them, click each slider on the page and press Delete. The parameter stays.)

| Name | Data type | Min | Max | Increment | Default |
|---|---|---|---|---|---|
| MtM limit | Decimal number | 1 | 10 | 0.5 | 5 |
| Ladder tolerance | Whole number | 1 | 10 | 1 | 5 |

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

Each step below is one action. Do them in order and save (Ctrl+S) at the end of each
section.

### 3.0 Words used in this part

- **Canvas**: the big white page in the middle where the charts go.
- **Visualizations pane**: the pane on the right with the grid of chart icons. Under the
  icons are boxes like X-axis, Y-axis, Legend, Rows and Values. These are called **wells**.
  You fill them by dragging fields or measures into them.
- **Data pane**: the pane on the far right that lists your tables and measures.
- **Build visual / Format visual**: two tabs at the top of the Visualizations pane. Build
  visual (the chart icon) is where the wells are. Format visual (the paintbrush) is where
  you change how it looks.
- **Selecting a visual**: click once on it so a border appears around it. Whatever you
  change in the Visualizations pane then applies to that visual.
- **Clicking on blank canvas**: click an empty part of the page first whenever you're
  about to add a new visual. Otherwise Power BI changes the visual you have selected.

Be in Report view (top icon on the left) for the whole of Part 3.

### 3.1 Name the first page

1. At the bottom of the screen there's a tab called "Page 1". Double-click it.
2. Type `Position` and press Enter.

### 3.2 Header: page title

1. Go to the **Insert** tab at the top and click **Text box**.
2. Type `Position`.
3. Highlight the word and make it size 20 and bold, using the small toolbar that appears
   above the text box.
4. Drag the text box to the top-left corner of the canvas.
5. Drag its edges so it's about a quarter of the page wide and short.

### 3.3 Header: "as at" label

1. Click on blank canvas.
2. In the Visualizations pane, click the **Card** icon (a box with "123" on it).
3. In the Data pane, open Measures and drag **As at label** into the card's **Fields** box
   (it may be called **Data** in your version).
4. Drag the card to just right of the title, and make it the same height.
5. With the card selected, go to Format visual. Turn off the category label if it's shown
   (under Visual > Category label, or Callout value > Label), so only the text shows.

### 3.4 Header: As at slicer

1. Click on blank canvas.
2. Click the **Slicer** icon (a funnel with a small list).
3. In the Data pane, open the **As at** table and drag **Month label** into the slicer's
   **Field** box.
4. Go to Format visual > Visual > **Slicer settings**.
5. Under Options, set **Style** to **Dropdown**.
6. Under Selection, turn on **Single select**.
7. Still in Format visual, go to Visual > **Slicer header**, and change the title text to
   `As at (end of month)`.
8. Open the dropdown on the slicer and pick **Mar 2026**. That shows the whole story.
9. Drag the slicer to the top-right area of the canvas.

### 3.5 Header: Strategy slicer

1. Click on blank canvas.
2. Click the **Slicer** icon again.
3. Drag **Strategy** from the Strategy table into the **Field** box.
4. Format visual > Visual > Slicer settings: set **Style** to **Tile** and turn on
   **Single select**.
5. Click **Margin protection (chosen)** on the slicer.
6. Drag the slicer next to the As at slicer, along the top. Stretch it so all three
   tiles fit.

The header is done. Save.

### 3.6 Position page: season table

This shows where each season stands at the end of the picked month.

1. Click on blank canvas.
2. Click the **Matrix** icon (a grid with a bold top row and left column).
3. Drag **Season** from the Season table into **Rows**.
4. Drag these measures into **Values**, one at a time, in this order:
   - Hedge % (as at)
   - Target % (as at)
   - Open volume (as at)
   - WAP (as at)
   - Market (as at)
   - MtM (as at)
5. Place it under the header on the left half of the page.
6. Optional tidy-up: in the Values well, double-click each name and remove " (as at)",
   for example "Hedge % (as at)" becomes "Hedge %". This only renames it in this visual.

Check: pick the **Standard ladder** tile and **May 2024** in the As at dropdown. The W24
row should show WAP 138.23 and MtM −€5,092,739. Then set them back to margin protection
and Mar 2026.

### 3.7 Position page: two cards

1. Click on blank canvas.
2. Click **Card** and drag **Alerts as at** into it.
3. Click on blank canvas.
4. Click **Card** and drag **Saving vs ladder to date** into it.
5. Put both cards side by side to the right of the matrix.

Check: with margin protection and Mar 2026, Saving vs ladder to date shows €88,847 (it
may show as €88.85K, which is the same).

### 3.8 Position page: hedge % chart

This shows the cover building up month by month against the target and the ladder.

1. Click on blank canvas.
2. Click the **Line chart** icon.
3. Drag **Month label** from the **Months** table (not As at) into **X-axis**.
4. Drag **Hedge % (trend)**, **Target % (trend)** and **Shadow ladder % (trend)** into
   **Y-axis**.
5. Drag **Season** from the Season table into **Small multiples**. You'll get four little
   charts, one per season.
6. Make the chart fill the bottom half of the page.
7. With the chart selected, click the third tab at the top of the Visualizations pane, the
   magnifying glass (**Analytics**). If you don't have it, look in Format visual for
   **Reference line** instead.
8. Open **Constant line** (it may be called Y-axis constant line) and click **Add line**.
   Set the value to `0.7`. Turn on **Data label** and change its text to `Band low`, if
   your version allows custom text.
9. Click **Add line** again, set the value to `0.9` and label it `Band high`.

Check: move the As at dropdown to an earlier month. The lines should stop at that month.
Put it back to Mar 2026 and save.

### 3.9 Make the other three pages

1. Click the **+** next to the page tabs at the bottom. Double-click the new tab and name
   it `Value`.
2. Do the same twice more for `Discipline` and `Alerts`.

### 3.10 Copy the header onto the other pages

Doing this with copy and paste means one pick of the slicers changes every page.

1. Go back to the Position page.
2. Click the title text box, then hold **Ctrl** and click the "as at" card, the As at
   slicer and the Strategy slicer. All four should be selected.
3. Press **Ctrl+C**.
4. Go to the Value page and press **Ctrl+V**.
5. A box pops up asking if you want to sync the visuals. Click **Sync**.
6. Change the title text from "Position" to "Value".
7. Repeat steps 4 to 6 on the Discipline and Alerts pages.

Check: on the Alerts page, change the Strategy slicer to Value. Go back to Position. It
should say Value there too. Set it back to margin protection.

If no sync box popped up: go to **View > Sync slicers**. Click each slicer and tick every
page in both columns (the eye and the sync arrows).

### 3.11 Value page

1. Go to the Value page.
2. Click on blank canvas, then click **Line chart**.
3. Drag Months **Month label** into X-axis, **Saving vs ladder (trend)** into Y-axis and
   **Strategy** into **Legend**.
4. Put it in the top-left area under the header.
5. You want this chart to always show all three strategies, so turn off the Strategy
   slicer for this one chart:
   - Click the Strategy slicer to select it.
   - Go to the **Format** tab at the top and click **Edit interactions**.
   - Small icons appear at the top corner of each visual. On the saving chart, click the
     circle with a line through it (**None**).
   - Click **Edit interactions** again to switch it off.
6. Click on blank canvas, then click **Stacked column chart**.
7. Drag Months **Month label** into X-axis, **MtM (trend)** into Y-axis and **Season**
   into **Legend**. Put it top-right.
8. Click on blank canvas, then click **Line chart**.
9. Drag Months **Month label** into X-axis, **WAP (trend)** and **Market (trend)** into
   Y-axis and **Season** into **Small multiples**. Put it across the bottom.
10. Click on blank canvas, click **Card** and drag in **Realised P&L to date**.
11. Click on blank canvas, click **Card** and drag in **Saving vs ladder to date**.
12. Put both cards in any gap near the top.

Check: at Mar 2026, the saving chart ends at about €89k for margin protection, about €290k
for value and 0 for the standard ladder. Save.

### 3.12 Discipline page

1. Go to the Discipline page.
2. Add three cards (blank canvas, Card, drag in the measure) for **Purchases to date**,
   **Off-model trades to date** and **Volume vs shadow ladder to date**. Line them up
   under the header.
3. Click on blank canvas, then click **Clustered column chart**.
4. Drag Months **Month label** into X-axis, **Booked (trend)** and
   **Shadow ladder (trend)** into Y-axis and **Season** into **Small multiples**. Put it in
   the middle of the page.
5. Click on blank canvas, then click **Table** (a grid without the bold left column).
6. From the **Trades** table, tick or drag these columns in this order: Season, Trade date,
   Trade price c/th, Rule 1 price vs 60-day average %, Rule 1 multiplier, Rule 2 price
   rank, Target %, Model th/d, Booked th/d, Shadow ladder th/d, Hedge % after, WAP after
   c/th, Note.
7. If Trade date shows as Year, Quarter, Month, Day, click the small arrow next to it in
   the Columns well and pick **Trade date** instead of Date Hierarchy.
8. Put the table across the bottom.
9. Now hide trades after the picked month. With the table selected, open the **Filters**
   pane (the narrow pane between the canvas and Visualizations; click its arrow if it's
   collapsed).
10. Drag the **Trade shown** measure into **Filters on this visual**, into the box that
    says "Add data fields here".
11. Set "Show items when the value" to **is**, type `1`, and click **Apply filter**.

Check: pick Jun 2024 in the As at dropdown. The table should show only the May and June
2024 trades. Put it back to Mar 2026 and save.

### 3.13 Alerts page: sliders

1. Go to the Alerts page.
2. Click on blank canvas, then click **Slicer**.
3. Drag the **MtM limit** column from the **MtM limit** table into the Field box.
4. Format visual > Visual > Slicer settings: set Style to **Single value**. It turns into
   a slider.
5. Check it shows 5. If not, type 5 into it.
6. Repeat steps 2 to 5 for **Ladder tolerance**.
7. Put both sliders under the header on the left.

### 3.14 Alerts page: cards

1. Add a card for **Alerts as at**.
2. Add a card for **Alerts to date**.
3. Put them next to the sliders.

### 3.15 Alerts page: monthly alert table

1. Click on blank canvas, then click **Matrix**.
2. Drag Months **Month label** into **Rows**.
3. Drag **Season** into **Rows** too, underneath Month label.
4. Drag these into **Values**: MtM limit alerts, Behind ladder alerts, Band alerts,
   Off-model trades, Missing prices, Total alerts.
5. Hide months after the picked one: with the matrix selected, drag **Month shown** into
   Filters on this visual, set it to **is** `1` and click Apply filter.
6. Colour the alerts red: in the Values well, click the small arrow next to
   **MtM limit alerts** and choose **Conditional formatting > Background color**.
7. Set Format style to **Rules**. Make the rule: If value **>** `0` (Number), then pick a
   light red colour. Click OK.
8. Repeat steps 6 and 7 for each of the other five values.
9. Make the matrix fill the left half of the page under the cards.

To see the season rows, click the forked arrow icon at the top of the matrix (Expand all
down one level).

### 3.16 Alerts page: simulation table and notes

1. Click on blank canvas, then click **Table**.
2. From the **Simulation** table, drag in: Strategy, Chance of costing over EUR 1m more,
   Worst 5% extra cost EUR, 1-in-20 extra cost EUR.
3. Put it top-right. This table isn't linked to the slicers, so it always shows all three.
4. Go to Insert > Text box and paste in the five alert definitions from section 2.5
   ("What each alert means"). Put it bottom-right.

Check: move the Ladder tolerance slider from 5 to 3. Behind ladder alerts should go up. Set
it back to 5 and save.

### 3.17 Final look

1. Go through each page with margin protection and Mar 2026 picked.
2. Make sure nothing overlaps and every chart has room for its labels.
3. Save.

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
