# Design system

The product look: a professional construction-industry SaaS. A calm light interface with a full
dark mode, a deep-navy sidebar, cobalt-blue primary actions and a safety-orange accent used
sparingly. Original vector illustrations (blueprint grids, site skylines), no stock photos.

## Principles

1. **Clarity over decoration.** Money, quantities and status must be scannable; decoration never
   competes with data.
2. **One look everywhere.** Use the shared components; do not invent per-page styles.
3. **Both themes, always.** Every screen must look right in light and dark mode.
4. **Accessible by default.** Status is text plus colour; focus is visible; touch targets are 44 px
   on phones; contrast meets WCAG AA in both themes.
5. **Motion is subtle.** 150–200 ms fades and lifts; respect `prefers-reduced-motion`.

## Tokens (`frontend/src/index.css`)

| Token | Use |
|-------|-----|
| `bg-canvas` (body) | Page background |
| `bg-surface`, `bg-surface-raised` | Cards, panels, inputs, dialogs (never `bg-white`) |
| `brand-50…950` | Primary actions, selection, links in components (`bg-brand-600` buttons) |
| `accent-50…700` | Highlights only: active-nav marker, logo, hero accents, "new" markers |
| `ink-700…950` | Navy for the sidebar and hero banners (same in both themes) |
| `slate-*` | Text, borders, neutral fills. **Mirrored in dark mode**, so `text-slate-900` becomes light text automatically |
| `green/amber/red/blue/violet-*` | Status. Also mirrored in dark mode (`bg-green-50 text-green-800` works in both) |
| `shadow-card`, `shadow-raised`, `shadow-overlay` | Elevation levels |
| `animate-fade-in`, `animate-slide-up`, `animate-shimmer` | Motion |

**Dark mode rule:** because neutral and status palettes are mirrored under `html.dark`, write
light-mode classes only. Do **not** add `dark:` variants for slate/status colours (they would
invert twice). Use `dark:` only with `brand`, `accent` or `ink` (not mirrored), for example
`bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300`. On ink (navy) backgrounds use
white with opacity (`text-white/75`), never slate.

Typography: Inter Variable. Page title `text-2xl sm:text-[1.75rem] font-semibold tracking-tight`;
section title `text-base font-semibold`; body `text-sm`; labels `text-xs font-medium uppercase
tracking-wide text-slate-500`; numbers `tabular-nums`.

Radius: `rounded-xl` for cards and panels, `rounded-lg` for buttons and inputs, `rounded-full` for
pills and avatars. Spacing: cards `p-5`, page sections `gap-6`.

## Components (`frontend/src/components/`)

| Component | Notes |
|-----------|-------|
| `PageHeader` | `title`, `subtitle`, `actions`, optional `icon` (lucide icon, shown in a brand tile) and `eyebrow` (section name) |
| `Card` | `title`, optional `icon`, `description`, `actions` |
| `Button` / `ButtonLink` | `variant`: primary, secondary, ghost, danger; `size`: sm, md; `loading`; `icon` |
| `StatusBadge` | Pill with dot; tones for every workflow status |
| `Empty` | Illustration (`art`: clipboard, search, inbox, none), `title`, `action` |
| `Loading`, `Skeleton` | Shimmer placeholders |
| `ErrorState` | Message, reference id, retry when it can help |
| `TableScroll` | Wrap every table; the page never scrolls sideways |
| `DefinitionList`, `Pagination`, `BackLink` | |
| `ConfirmDialog` (`useConfirm`), `Toast` (`useToast`) | Financial/destructive confirmations and success messages |
| `illustrations.tsx` | `LogoMark`, `BlueprintGrid`, `SiteSkyline`, `EmptyArt` |
| `CommandPalette` | ⌘K / Ctrl+K: pages and record search |

Icons: `lucide-react`, `size-4` inline, `size-5` in headers, always `aria-hidden` with a text label
nearby. Tables get consistent header styling and row hover from the base stylesheet.

## Patterns

- **List pages:** `PageHeader` with icon + primary action → a filter bar (search with icon, selects)
  in a `Card`-like toolbar → table in a bordered `rounded-xl` surface with `TableScroll` →
  `Pagination`. Empty results use `Empty art="search"`.
- **Detail pages:** `BackLink` → header with record number, `StatusBadge`, key amounts and actions →
  for workflow records a status stepper (Requisition → PO → Delivery → Invoice → Approval →
  Export) → two-column layout on large screens (main content + facts/approval/timeline aside).
- **KPI tiles:** label, large `tabular-nums` value, optional trend sparkline and context line.
- **Charts:** hand-built SVG (no chart library), one hue for magnitude, status colours only for
  status, text labels and a table view; see the dataviz guidance in this repo's history.
- **Forms:** labels above fields, help text below, errors next to the field, primary action at the
  end; on phones fields are full width with 44 px controls.
