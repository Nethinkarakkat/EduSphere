# UI Restoration & Responsive Audit Report — EduSphere

Date: 2026-12-16
Scope: Full application — `static/css/style.css`, `templates/components/base.html`, all Admin / Faculty / Student / Auth templates, shared JS.

---

## 1. Problems Identified

### Critical (visual breakage)

1. **Dead nested media query — duplicate overview content on every screen size**
   A `@media (min-width: 768px)` block was nested *inside* `@media (max-width: 767px)` in `style.css`. The condition can never be true, so:
   - `.mobile-cards` was **never hidden on desktop** → Admin Dashboard Faculty Overview and Classroom Overview rendered the desktop table **and** the mobile card list simultaneously on all viewports.
   - `.mobile-overview-avatar` styles only existed inside the mobile block → the `<img>` avatars inside the always-visible mobile cards rendered at **natural image size** → "faculty profile images appearing excessively large".
   - `.classroom-grid` had **no desktop rule at all** → Admin → Classrooms cards collapsed to a single column on desktop.

2. **`table.tbl { min-width: 800px }` applied at base (all widths)**
   Added during mobile fixes, it forced every table — including half-width dashboard overview cards — to scroll horizontally on desktop, breaking the original fit.

3. **Unscoped `table { min-width: 800px }` in the 768–991px block**
   Applied to *all* tables (including the non-`.tbl` marksheet), not just wrapped ones.

4. **Undefined CSS variables used across ~20 templates**
   Templates reference `--border`, `--text`, `--text-muted`, `--muted`, `--bg`, `--body-bg`, but only `--border`/`--text`/`--text-muted`/`--body-bg` were defined — and only inside `[data-theme="dark"]`. In light mode every declaration using them was invalid at computed-value time → missing borders (profile info rows, form controls), wrong/missing text colors across profile pages, classrooms, dashboards, auth-adjacent pages.

5. **`.btn { width: 100% }` in the 768–991px tablet block**
   Every button on tablets became full-width — oversized header actions, card "View All" links, inline actions — causing the reported "oversized buttons / misaligned headers" at 768px.

6. **Sidebar avatar inline-size conflict**
   `base.html` hardcoded `width/height:48px` inline on `.sb-avatar`, overriding the CSS class (30px base / 52px mobile), so responsive sizing never applied.

7. **Profile page avatar overflow on small phones**
   `.avatar-container` shrinks to 180px at ≤380px but the inner `<img>`/fallback were hardcoded `240px` → clipped/overflowing avatar on the smallest screens.

8. **`.tbl-wrap` width conflict on mobile**
   A later `.tbl-wrap { width:100%; max-width:100% }` rule silently undid the intentional `calc(100% + 24px)` negative-margin bleed used for edge-to-edge table scrolling.

9. **Missing `.ico-purple` icon style** — used by 5 templates (Admin/Faculty/Student dashboards, exam instructions, analytics) but never defined → unstyled stat icons.

10. **`.password-toggle:hover` referenced `var(--bs-primary)`** — Bootstrap variable that doesn't exist in this project (no Bootstrap CSS) → dead hover color.

### Secondary (consistency / cleanup)

- `.card { padding: 16px }` on ≤767px added padding *on top of* `.card-head`/`.card-body` padding → double padding, inconsistent card proportions vs desktop.
- Duplicate `.stats-grid` / `.stat-grid` definitions and divergent breakpoints (admin stats went 3-per-row at 992–1199px while faculty/student stayed 4-per-row).
- Dead `.stats-card*` selectors (no such classes in any template).
- Dead `.profile-layout` / `.exam-layout` / `.profile-main` / `.exam-form` rules — all three profile templates and `create_exam.html` define these layouts in their own `<style>` blocks, which always win the cascade.
- `.mobile-overview-*` styles defined only inside the mobile media query (moved to base so the pattern is defined once).
- `.responsive-table-container` (used by Admin Dashboard pending-approvals/activity tables) was missing from all mobile/tablet table rules.
- Duplicate `.card-body`, `.filter-form`, `.form-control`, `.form-row`, `.badge`, `.chart-container`, `.pagination`, `.alert`, `.empty`, `.modal-*` declarations across the ≤767px and ≤380px blocks.
- `.topbar-left` subtitle (`<p>`) rendered as a flex item beside the title on mobile instead of underneath.
- `.exam-topbar` / `.exam-footer` (standalone exam attempt page) had no mobile wrap rules.

## 2. Root Causes

- Successive "mobile fix" commits appended overrides at the end of `style.css` without removing earlier rules, producing nested/impossible media queries, selector-scope creep (`table` instead of `.tbl`), and duplicate declarations.
- Templates evolved to use short variable names (`--border`, `--muted`…) that were only ever defined for dark mode; no light-theme aliases existed.
- Avatar sizing relied on inline styles that bypassed the class-based responsive system.

## 3. Files Modified

| File | Changes |
|---|---|
| `static/css/style.css` | ~350 lines net removed. Added legacy var aliases, `.ico-purple`, base rules for `.mobile-cards`/`.desktop-table`/`.classroom-grid`/`.mobile-overview-*`, `.sb-avatar` fill rules; removed `min-width:800px` from base `.tbl`; scoped all tablet/mobile table rules to `.tbl` inside scroll wrappers; removed dead `.stats-card`/`.profile-layout`/`.exam-layout` rules; fixed `.btn{width:100%}` on tablets; removed `.card{padding}` mobile override; fixed `.tbl-wrap` width conflict; added `.topbar-left p` subtitle rule and `.exam-topbar`/`.exam-footer` mobile rules; fixed `--bs-primary` → `--primary`; consolidated ≤767/≤380 duplicates. |
| `templates/components/base.html` | Sidebar avatar markup → class-driven (`.sb-avatar`, `.sb-avatar-fallback`), removed inline pixel sizes. |
| `templates/admin/admin_profile.html` | Profile avatar `<img>`/fallback → `width/height:100%` so it scales inside `.avatar-container`. |
| `templates/faculty/faculty_profile.html` | Same avatar fix. |
| `templates/student/student_profile.html` | Same avatar fix. |

No backend, route, schema, auth, or JavaScript logic was changed.

## 4. CSS Cleanup Performed

- Eliminated the impossible nested `@media (min-width:768px)` inside `@media (max-width:767px)`; the desktop-table/mobile-cards/classroom-grid rules now live at base + proper mobile breakpoints.
- Consolidated the three table-wrapper selectors (`.tbl-wrap`, `.table-responsive`, `.responsive-table-container`) into shared rule groups instead of three diverging copies.
- Removed ~110 lines of dead/duplicated mobile overrides (stats-card, profile/exam-layout, repeated card-body/tbl-wrap/filter-form/form blocks).
- Unified `.stats-grid` to 4 columns at 992–1199px to match `.stat-grid`.
- Preserved all existing CSS variables and the `[data-theme]` architecture; theme colors still come from variables only.

## 5. Pages Audited

- **Admin:** dashboard, users, add/edit/view user, classrooms, exams, reports (×2), activity log, profile, change password
- **Faculty:** dashboard, classrooms (+create/edit), exams, create/edit exam, questions (add/edit/view/select/bank), results, analytics, integrity, archive, preview, profile, change password
- **Student:** dashboard, classrooms (+detail ×2), exams, attempt exam, instructions, join classroom, results (list + printable card), analytics, profile, change password
- **Auth:** login, signup, complete profile
- **Shared:** `base.html`, all modals (crop/delete/warn/submit), `app.js`, `theme-manager.js`, `chart-config.js`

## 6. Verification

- **CSS validity:** brace balance checked (669/669); app imports and starts cleanly; `/` (login) → 200, `/signup` → 200, `/static/css/style.css` → 200.
- **Desktop:** `.mobile-cards` now `display:none` ≥768px → overview tables render alone; `.classroom-grid` restored to `auto-fill minmax(280px,1fr)`; `.tbl` no longer forces 800px → tables fit their cards; `.stats-grid`/`.stat-grid` consistent 4-up; tablet buttons no longer forced full-width.
- **Mobile (≤767px):** tables switch to `.mobile-cards` cards; `.desktop-table` hidden; sidebar is an off-canvas drawer; subtitle drops below the title; buttons keep auto width with 44px touch targets; `.tbl` inside wrappers keeps `min-width:720px` with internal horizontal scroll only.
- **Small phones (≤380px):** avatar container 180px with fluid inner image; classroom-code card wraps; topbar actions compact.
- **Light/Dark:** legacy variable aliases make `--border`/`--muted`/`--text`/`--bg` resolve correctly in both themes (previously broken in light mode); `.ico-purple` defined for both themes; no new hardcoded colors introduced.
- **Backend:** untouched — no routes, queries, auth, submission, or evaluation logic modified.

## 7. Remaining Issues / Notes

- `templates/student/results.html` and `templates/student/student_results.html` are intentionally styled as a printable "official result card" (hardcoded paper colors + `@media print` rules). Left as-is by design; in dark mode it presents as a white document, which matches its print purpose.
- `templates/admin/view_user.html` uses an inline `grid-template-columns:repeat(2,1fr)` without a mobile collapse — readable at 320px but could be converted to `.form-row`-style classes in a future pass.
- Visual verification was performed via code/cascade analysis and server smoke tests; pixel-level checks at every breakpoint should be confirmed in a browser pass.
