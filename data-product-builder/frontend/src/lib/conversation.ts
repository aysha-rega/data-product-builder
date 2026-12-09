import { create } from 'zustand'
import { chat, type Message, type RequestRow } from './api'

// What the assistant is doing, in words, while a tool runs (shown as "Working: ..."; the tool names themselves are
// only shown with the agent-steps toggle on).
export const ACTIVITY: Record<string, string> = {
  load_skill: 'Thinking',
  browse_catalog: 'Looking at the catalog',
  describe_table: 'Reading the columns',
  lookup_kpi: 'Checking the KPI library',
  find_existing_product: 'Checking what already exists',
  set_inputs: 'Checking the source data',
  choose_kpi: 'Setting up the KPI',
  set_custom_kpi: 'Setting up the KPI',
  set_output: 'Saving the details',
  show_contract_card: 'Preparing the data contract',
  edit: 'Updating the contract',
  approve_contract: 'Preparing the results from the real data',
  retry_preview: 'Running the preview',
  approve_model: 'Building it and sending it for approval',
  decline: 'Closing the request',
  cancel: 'Cancelling the request',
}

type Conversation = {
  messages: Record<string, Message[]>
  busy: Record<string, string | null>   // request id → what it's doing now, or null
  details: boolean                      // show the agent's steps (skills, tools)
  load: (requestId: string, messages: Message[], replace?: boolean) => void
  send: (requestId: string, text: string, reason?: string, onRequest?: (request: RequestRow) => void) => Promise<void>
  toggleDetails: () => void
}

export const useConversation = create<Conversation>((set, get) => ({
  messages: {},
  busy: {},
  details: false,
  // the server's copy is loaded once; again (replace) when something happened outside this page (a review merged)
  load: (requestId, messages, replace = false) =>
    set((state) =>
      state.messages[requestId] && !(replace && !state.busy[requestId] && messages.length > state.messages[requestId].length)
        ? state
        : { messages: { ...state.messages, [requestId]: messages } },
    ),
  toggleDetails: () => set((state) => ({ details: !state.details })),
  send: async (requestId, text, reason, onRequest) => {
    if (get().busy[requestId]) return
    const update = (change: (messages: Message[]) => Message[]) =>
      set((state) => ({ messages: { ...state.messages, [requestId]: change(state.messages[requestId] ?? []) } }))
    const setBusy = (value: string | null) => set((state) => ({ busy: { ...state.busy, [requestId]: value } }))
    update((messages) => [...messages, { role: 'user', text }, { role: 'assistant', text: '', tools: [] }])
    setBusy('Thinking')
    // the assistant's reply is the last message; a second card in one turn gets a message of its own
    const reply = (change: (message: Message) => Message) =>
      update((messages) => [...messages.slice(0, -1), change(messages[messages.length - 1])])
    try {
      await chat(requestId, text, reason, (event) => {
        if (event.type === 'tool' && event.status === 'start') {
          if (ACTIVITY[event.name]) setBusy(ACTIVITY[event.name])
          reply((message) => ({ ...message, tools: [...(message.tools ?? []), event.name] }))
        } else if (event.type === 'text') {
          reply((message) => ({ ...message, text: message.text ? `${message.text}\n${event.text}` : event.text }))
        } else if (event.type === 'card') {
          update((messages) => {
            const last = messages[messages.length - 1]
            return last.card
              ? [...messages, { role: 'assistant', text: '', card: event.card }]
              : [...messages.slice(0, -1), { ...last, card: event.card }]
          })
        } else if (event.type === 'error') {
          reply((message) => ({ ...message, text: event.message }))
        } else if (event.type === 'request') {
          onRequest?.(event.request)
        }
      })
    } catch (error) {
      reply((message) => ({ ...message, text: `Couldn't reach the assistant: ${(error as Error).message}` }))
    } finally {
      setBusy(null)
    }
  },
}))
