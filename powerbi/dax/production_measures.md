# Day 10 — Production Performance DAX

Create individual measures in FactBatteryMonth. The formulas below record the measures supplied during Day 10; they are not an executable combined DAX script. Reuse the core production measures documented in [core_measures.md](core_measures.md). The Reporting Months helper was added after a missing-measure error.

```dax
Reporting Months =
DISTINCTCOUNT ( FactBatteryMonth[report_month] )
```

```dax
Prior Year Matched Oil (m³) =
VAR SelectedMonths =
    VALUES ( DimDate[month_start] )
VAR MonthCount =
    COUNTROWS ( SelectedMonths )
VAR PriorMonths =
    SELECTCOLUMNS (
        SelectedMonths,
        "PriorMonth",
        EDATE ( DimDate[month_start], -12 )
    )
VAR PriorMonthCount =
    CALCULATE (
        [Reporting Months],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( PriorMonths, DimDate[month_start] )
    )
VAR PriorOil =
    CALCULATE (
        [Oil Produced (m³)],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( PriorMonths, DimDate[month_start] )
    )
RETURN
    IF (
        HASONEVALUE ( DimDate[report_year] )
            && MonthCount > 0
            && [Reporting Months] = MonthCount
            && PriorMonthCount = MonthCount,
        PriorOil,
        BLANK ()
    )
```

```dax
Prior Year Matched Gas (1,000 m³) =
VAR SelectedMonths =
    VALUES ( DimDate[month_start] )
VAR MonthCount =
    COUNTROWS ( SelectedMonths )
VAR PriorMonths =
    SELECTCOLUMNS (
        SelectedMonths,
        "PriorMonth",
        EDATE ( DimDate[month_start], -12 )
    )
VAR PriorMonthCount =
    CALCULATE (
        [Reporting Months],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( PriorMonths, DimDate[month_start] )
    )
VAR PriorGas =
    CALCULATE (
        [Gas Produced (1,000 m³)],
        REMOVEFILTERS ( DimDate ),
        TREATAS ( PriorMonths, DimDate[month_start] )
    )
RETURN
    IF (
        HASONEVALUE ( DimDate[report_year] )
            && MonthCount > 0
            && [Reporting Months] = MonthCount
            && PriorMonthCount = MonthCount,
        PriorGas,
        BLANK ()
    )
```

```dax
Oil Matched YoY % =
VAR CurrentOil = [Oil Produced (m³)]
VAR PriorOil = [Prior Year Matched Oil (m³)]
RETURN
    IF (
        NOT ISBLANK ( CurrentOil )
            && NOT ISBLANK ( PriorOil )
            && PriorOil > 0,
        DIVIDE ( CurrentOil - PriorOil, PriorOil ),
        BLANK ()
    )
```

```dax
Gas Matched YoY % =
VAR CurrentGas = [Gas Produced (1,000 m³)]
VAR PriorGas = [Prior Year Matched Gas (1,000 m³)]
RETURN
    IF (
        NOT ISBLANK ( CurrentGas )
            && NOT ISBLANK ( PriorGas )
            && PriorGas > 0,
        DIVIDE ( CurrentGas - PriorGas, PriorGas ),
        BLANK ()
    )
```

Format the prior-year volumes as decimal numbers and the YoY measures as percentages with two decimal places. Do not multiply these DAX fractions by 100 before applying percentage formatting.

VALUES collects the distinct month-start dates in the current date context. EDATE shifts each by 12 months. CALCULATE replaces date filters with the shifted month set through REMOVEFILTERS and TREATAS, retaining non-date filters. The month-count guard checks fact-record coverage, not non-null coverage for each production measure. The single-year guard applies to the date context of each visual cell. Ratios use a positive baseline; no minimum positive-volume threshold is enforced. A battery's missing prior-year period is not interpreted as zero production. These measures do not match battery cohorts between years. Verified overall and operator 0007 examples are in the [dashboard documentation](../../docs/powerbi_production_performance.md); broader edge cases remain unverified.
