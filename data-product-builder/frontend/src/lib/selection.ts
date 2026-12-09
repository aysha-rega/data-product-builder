import { create } from 'zustand'

export const NONE: string[] = []   // one shared empty list, so a selector returns the same value every render

// The input tables picked for each request, before they're handed to the agent (Phase 2: set_inputs).
type Selection = {
  inputs: Record<string, string[]>   // request id → full table names
  toggle: (requestId: string, table: string) => void
}

export const useSelection = create<Selection>((set) => ({
  inputs: {},
  toggle: (requestId, table) =>
    set((state) => {
      const current = state.inputs[requestId] ?? []
      const next = current.includes(table) ? current.filter((name) => name !== table) : [...current, table]
      return { inputs: { ...state.inputs, [requestId]: next } }
    }),
}))
