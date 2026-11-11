# Mobile app checklist

Read for `type` = mobile app. Web apps are measured in the browser at 390 px; native apps are reviewed from
screenshots, and the report says that no browser measurements were possible.

## Reading screenshots

- Use the `screens` answer from the interview (device and each screen's purpose). Estimate sizes only when the
  scale is known (device width in points or a known element size) and label them as estimates.
- Review each screen separately, then the flow between screens.

## Checklist

- [ ] Each screen has one job and one primary action, placed within thumb reach (lower half) (H1, H4).
- [ ] Touch targets at least 44 pt (iOS) or 48 dp (Android); spacing between targets so they are not hit by mistake
      (R5).
- [ ] Navigation: a visible way back on every screen; tab bar of three to five items with labels; the current
      location is clear.
- [ ] Text at least 12 pt, body around 16–17 pt; supports the system text size setting where possible (T5).
- [ ] Safe areas respected: nothing under the notch, status bar, home indicator or rounded corners (R3).
- [ ] States designed for every list and form: empty, loading, error, offline, no permission (D5, I6).
- [ ] Forms: right keyboard type per field, labels above fields, inline errors next to the field, the primary
      button stays visible above the keyboard (I3).
- [ ] Lists: one or two lines per item, the key value right-aligned, swipe actions duplicated in a visible menu
      (D3, I1).
- [ ] Light and dark appearance both designed; contrast 4.5:1 (C2, C4).
- [ ] Platform conventions followed (iOS Human Interface Guidelines, Material Design) unless the brand overrides them
      on purpose; the report records any deliberate deviation.
- [ ] Destructive actions ask for confirmation and can be undone where possible.
