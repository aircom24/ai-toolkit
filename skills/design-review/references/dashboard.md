# Dashboard checklist

Read for `type` = dashboard (monitoring, KPIs, budgets, operations). Ids refer to the principles catalogue.

## Summary row

- [ ] The one question the dashboard answers is answered in the first row, before any chart (H1, H3).
- [ ] Three to six summary tiles at most; each has one number, its unit, the period and the change against a
      reference (H4, H5, W2).
- [ ] Tiles show state in form: on track, warning, critical as a stripe or chip plus a word, not colour alone (S1, S2).

## Charts

- [ ] Each chart answers one question named in its title ("Spending per category, this month").
- [ ] Marks, ticks and labels use one scale; labels name values the chart reaches; axes start at zero for bars.
- [ ] Time series: consistent period, the latest point emphasized, gaps visible as gaps.
- [ ] Chart text and lines use theme tokens and stay readable in dark mode (C1, C2, C4).
- [ ] A table view or the exact numbers are available for every chart (V3, I3).

## Layout and behaviour

- [ ] Grid of equal-width cards that fills its rows; no lone tile (L5).
- [ ] Detail lists under the charts follow the data page checklist rules for rows (D2–D4).
- [ ] Data freshness shown: last update time and source; stale data marked (W3, V2).
- [ ] Empty, loading and error states are designed, not blank (D5, I6).
- [ ] Filters (period, category) are visible, with the active filter stated in words.
- [ ] Below 640 px tiles stack two per row or one, charts keep their labels readable (R2).
- [ ] Example data is labelled as example until real data is connected (V2).
