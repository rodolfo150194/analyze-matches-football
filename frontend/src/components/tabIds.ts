/**
 * DOM id helpers shared between `Tabs` (tab buttons) and callers' own
 * `role="tabpanel"` elements, given a shared `idPrefix` (needed because
 * `Tabs` can be mounted more than once on the same page — e.g. the
 * page-level tab shell and a nested sub-tab group — and ids must stay
 * unique). Kept in their own module, not exported from `Tabs.tsx`, so that
 * file only exports the component (fast-refresh friendly).
 */
export function tabButtonId(idPrefix: string, tabId: string): string {
  return `${idPrefix}-tab-${tabId}`
}

export function tabPanelId(idPrefix: string, tabId: string): string {
  return `${idPrefix}-panel-${tabId}`
}
