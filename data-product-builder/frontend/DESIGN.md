# Design brief: GEA Data Product Builder

Written before the build, per Anthropic's frontend-design skill. Tokens live in `src/index.css`.

## Who and why
Business owners and executives at GEA commission governed data products (KPIs such as TRIR) without writing code.
They need to trust what they approve. The page should feel calm and precise, like a well-made engineering document.

## Direction: refined industrial
- **One bold move:** the sidebar is a solid band of GEA blue with the white logo. That's the brand moment. Everything
  else is restrained: white working surfaces on a cool paper ground, hairline rules, generous space.
- **Type:** Instrument Sans (variable, bundled with the app, never loaded from a CDN) for everything. It's precise
  without being cold. Weights 400, 500 and 600. Tabular figures for numbers. JetBrains Mono appears only inside
  "Technical details". Sizes: 12.5, 14, 15, 18, 24.
- **Colour:**
  - Brand fill `#0303B8`, the GEA logo blue (read from the official SVG), used for primary actions and the sidebar.
    Accent text uses the same blue in light mode and a lighter tint in dark mode for contrast.
  - Neutrals are blue-tinted greys.
  - Status colours are used only for status: ok green, warning amber, problem red.
- **Shape:** radius 8 px for controls and 10 px for cards. Cards carry meaning through a 3 px left rule (contract =
  brand, results = ink, done = ok, closed = neutral) instead of being identical boxes. Shadows almost none.
- **Motion:** only in answer to an action. A new card rises 6 px and fades in over 160 ms; expanders open in 120 ms.
  `prefers-reduced-motion` turns this off.

## Rules
- Words: sentence case, active verbs ("Approve contract", "Request changes", "Send for approval"). No tracked
  all-caps labels, no ids or file names outside Technical details.
- The page never scrolls past the screen on the workspace: the conversation scrolls, the input stays put.
- Accessibility: WCAG AA contrast in both themes, visible focus, everything reachable by keyboard, tooltips on focus
  too.
