// The values the statusline mod keeps in $.state.

/** Whether the totals panel above the prompt is open. */
export type TotalsOpen = boolean

declare module 'claude-code' {
  interface PluginState {
    statusline: { totalsOpen: TotalsOpen }
  }
}
