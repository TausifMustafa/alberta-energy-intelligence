# Flaring & Venting DAX — Day 11

Implementation reference; eight measures created locally and targeted SQL/DAX reconciliation passed on December 15, 2026. See the [report documentation](../../docs/powerbi_flaring_venting.md) for evidence and remaining limitations.
Create each of the eight measures individually in `FactBatteryMonth` using Modeling > New measure. Reuse `Gas Flared (1,000 m³)`, `Gas Vented (1,000 m³)` and `Reporting Months` from the existing [core measures](core_measures.md). Do not overwrite existing measures.

```dax
Flared Complete Volume (1,000 m³) =
VAR RowsInScope = COUNTROWS ( FactBatteryMonth )
RETURN
    IF (
        RowsInScope > 0
            && COUNT ( FactBatteryMonth[gas_flared_1000_m3] ) = RowsInScope
            && MIN ( FactBatteryMonth[gas_flared_1000_m3] ) >= 0,
        [Gas Flared (1,000 m³)],
        BLANK ()
    )
```

```dax
Vented Complete Volume (1,000 m³) =
VAR RowsInScope = COUNTROWS ( FactBatteryMonth )
RETURN
    IF (
        RowsInScope > 0
            && COUNT ( FactBatteryMonth[gas_vented_1000_m3] ) = RowsInScope
            && MIN ( FactBatteryMonth[gas_vented_1000_m3] ) >= 0,
        [Gas Vented (1,000 m³)],
        BLANK ()
    )
```

```dax
Flared + Vented (1,000 m³) =
VAR Flared = [Flared Complete Volume (1,000 m³)]
VAR Vented = [Vented Complete Volume (1,000 m³)]
RETURN
    IF (
        NOT ISBLANK ( Flared ) && NOT ISBLANK ( Vented ),
        Flared + Vented,
        BLANK ()
    )
```

```dax
Venting Share % =
DIVIDE ( [Vented Complete Volume (1,000 m³)], [Flared + Vented (1,000 m³)] )
```

```dax
Prior Year Matched Flared (1,000 m³) =
VAR SelectedMonths = VALUES ( DimDate[month_start] )
VAR MonthCount = COUNTROWS ( SelectedMonths )
VAR PriorMonths =
    SELECTCOLUMNS (
        SelectedMonths,
        "PriorMonth", EDATE ( DimDate[month_start], -12 )
    )
VAR PriorMonthCount =
    CALCULATE (
        [Reporting Months],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( PriorMonths, DimDate[month_start] )
    )
VAR PriorVolume =
    CALCULATE (
        [Flared Complete Volume (1,000 m³)],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( PriorMonths, DimDate[month_start] )
    )
RETURN
    IF (
        HASONEVALUE ( DimDate[report_year] )
            && MonthCount > 0
            && [Reporting Months] = MonthCount
            && PriorMonthCount = MonthCount,
        PriorVolume,
        BLANK ()
    )
```

```dax
Flaring Matched YoY % =
VAR CurrentVolume = [Flared Complete Volume (1,000 m³)]
VAR PriorVolume = [Prior Year Matched Flared (1,000 m³)]
RETURN
    IF (
        NOT ISBLANK ( CurrentVolume )
            && NOT ISBLANK ( PriorVolume )
            && PriorVolume > 0,
        DIVIDE ( CurrentVolume - PriorVolume, PriorVolume ),
        BLANK ()
    )
```

```dax
Prior Year Matched Vented (1,000 m³) =
VAR SelectedMonths = VALUES ( DimDate[month_start] )
VAR MonthCount = COUNTROWS ( SelectedMonths )
VAR PriorMonths =
    SELECTCOLUMNS (
        SelectedMonths,
        "PriorMonth", EDATE ( DimDate[month_start], -12 )
    )
VAR PriorMonthCount =
    CALCULATE (
        [Reporting Months],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( PriorMonths, DimDate[month_start] )
    )
VAR PriorVolume =
    CALCULATE (
        [Vented Complete Volume (1,000 m³)],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( PriorMonths, DimDate[month_start] )
    )
RETURN
    IF (
        HASONEVALUE ( DimDate[report_year] )
            && MonthCount > 0
            && [Reporting Months] = MonthCount
            && PriorMonthCount = MonthCount,
        PriorVolume,
        BLANK ()
    )
```

```dax
Venting Matched YoY % =
VAR CurrentVolume = [Vented Complete Volume (1,000 m³)]
VAR PriorVolume = [Prior Year Matched Vented (1,000 m³)]
RETURN
    IF (
        NOT ISBLANK ( CurrentVolume )
            && NOT ISBLANK ( PriorVolume )
            && PriorVolume > 0,
        DIVIDE ( CurrentVolume - PriorVolume, PriorVolume ),
        BLANK ()
    )
```

Format volumes as decimal numbers with one decimal place; percentage measures as percentages with two decimal places. Hide the two Complete Volume helpers from report view if desired. Absolute cards retain ordinary SUM behavior, which ignores nulls but does not turn all-null observations into zero. The new complete-volume helpers require every observed row to have a non-null, nonnegative value for the relevant metric. Combined volume and share require both measures to pass. No rows or a zero combined total yield blank share. No arbitrary minimum positive volume is imposed; small denominators can produce unstable percentages, so show absolute amounts and do not rank by percentages.

YoY shifts the selected distinct month starts by twelve months, preserves non-date filters and requires every selected month to have facts in both periods within a single selected year. Complete-volume helpers additionally guard metric-level missing/negative values. A missing or nonpositive prior total yields blank YoY. Actual zero current volume with a positive baseline yields -100%. This compares reported scopes, not matched-battery cohorts. Use the existing month-start slicer; do not add direct fact-date filters.

## Reproduce the two-scope DAX Query View reconciliation

Run the query below against the existing imported model. It expresses percentages in percent units for comparison with SQL; model measures themselves remain fractions. All 16 displayed results matched the independent SQL checks in the tested scopes. This is a query, not a new measure.

```dax
// Run in Power BI Desktop DAX Query View after creating all eight measures.
// Read-only query: default page scope and comparison operator.
EVALUATE
VAR Months = FILTER ( ALL ( DimDate[month_start] ),
    DimDate[month_start] >= DATE ( 2026, 1, 1 ) && DimDate[month_start] <= DATE ( 2026, 8, 1 ) )
RETURN
UNION (
    CALCULATETABLE (
        ROW ( "Scope", "2026 YTD all", "Flare", [Gas Flared (1,000 m³)],
              "Vent", [Gas Vented (1,000 m³)], "Combined", [Flared + Vented (1,000 m³)],
              "Vent share pct", 100 * [Venting Share %],
              "Prior flare", [Prior Year Matched Flared (1,000 m³)],
              "Prior vent", [Prior Year Matched Vented (1,000 m³)],
              "Flare YoY pct", 100 * [Flaring Matched YoY %],
              "Vent YoY pct", 100 * [Venting Matched YoY %] ),
        Months
    ),
    CALCULATETABLE (
        ROW ( "Scope", "2026 YTD 0007", "Flare", [Gas Flared (1,000 m³)],
              "Vent", [Gas Vented (1,000 m³)], "Combined", [Flared + Vented (1,000 m³)],
              "Vent share pct", 100 * [Venting Share %],
              "Prior flare", [Prior Year Matched Flared (1,000 m³)],
              "Prior vent", [Prior Year Matched Vented (1,000 m³)],
              "Flare YoY pct", 100 * [Flaring Matched YoY %],
              "Vent YoY pct", 100 * [Venting Matched YoY %] ),
        Months, TREATAS ( { "0007" }, DimOperator[oper_code] )
    )
)
```
