// The values the statusline mod keeps in $.state.

/** Which panel above the prompt is open: one at a time, or none. */
export type OpenPanel = 'project' | 'totals' | 'agents' | 'session' | null

declare module 'claude-code' {
  interface PluginState {
    statusline: { openPanel: OpenPanel }
  }
}
