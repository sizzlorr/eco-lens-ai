# EcoLensAI — Liquid Glass Design System & Spatial UI Rules

Canonical UI specification for Phase 4 (`frontend/`). Designed to deliver an **Apple Liquid Glass** aesthetic with **60 FPS performance**, **zero CSP friction**, and **full-page live LangGraph observability**.

---

## 1. Core Philosophy & Material Approach (Approach 1 — Pure CSS)

- **Pure CSS Liquid Glass:** Use **Tailwind CSS v4** (`@theme` tokens) + native CSS `backdrop-filter: blur() saturate()` + Fresnel specular `box-shadow` rims + CSS spring-like easing (`cubic-bezier(0.22, 1, 0.36, 1)`).
- **Zero Heavy Rendering Overhead:** Do **not** use SVG `<feDisplacementMap>` filters, WebGL/GLSL fragment shaders, or third-party liquid-glass npm wrappers (`liquid-glass-react`). Pure CSS guarantees identical cross-browser rendering (Chrome, Safari, Firefox), zero runtime listener bloat, and strict Nginx CSP compatibility.
- **No Glass-on-Glass (Apple HIG Rule):** Liquid Glass (`backdrop-filter`) is reserved strictly for **floating functional chrome** (3–5 surfaces max). High-density data surfaces (assistant messages, Markdown tables, Recharts charts, Admin tables) sit on crisp, opaque/high-opacity surfaces so text legibility and scrolling stay locked at 60 FPS.

---

## 2. Spatial Page Architecture (Full-Page Live Node Canvas + Floating Chat)

On the primary Chat workspace, the **entire viewport (`100vw × 100vh`)** acts as a live AI orchestration canvas with floating Liquid Glass chrome layered above it:

```text
+-----------------------------------------------------------------------+
|  [z-20] Floating Top Nav Pill (Brand | Chat/Admin | Context | Theme)  |
+-----------------------------------------------------------------------+
|                                |                                      |
|  [z-10] Floating Liquid Glass  |   [z-0] Full-Page Live LangGraph     |
|  Chat Workspace Panel          |   React Flow 7-Node Canvas           |
|  (~44–48% width, inset margin, |   (Visible across full viewport;     |
|   scrollable messages, inline  |    nodes animate, light up & pan     |
|   [n] citations, Recharts,     |    smoothly as SSE events stream)    |
|   floating composer dock)      |                                      |
|                                |   [z-10] Node State-Diff Inspector   |
+--------------------------------+--------------------------------------+
```

### Layer Rules
1. **`z-0` Full-Page Live Node Canvas (`100vw × 100vh`):**
   - Renders the 7-node LangGraph DAG (`classify_intent` → `retrieve_context` → `grade_relevance` → `execute_tools` / `build_chart_spec` → `generate_response` → `validate_and_finalize`) across the full page over a soft ambient eco-gradient mesh.
   - Left-side chat panel uses an inset outer margin (`16px`), leaving the entire right ~52–56% unobstructed on desktop; users can also collapse/minimize the chat panel to inspect the full-screen graph.
   - **Mobile (`< 1024px`):** Segmented pill switcher in the top bar toggles smoothly between **Chat** and **Live Graph** full-screen views without losing SSE state.
2. **`z-10` Floating Chat Workspace (`glass-chrome`):**
   - Houses session messages, inline `[n]` citation badges, embedded Recharts visualizations, and a pinned floating composer dock at the bottom (`max 2,000 chars` counter + Stop/Send button).
   - **Admin Mode:** When an Admin switches to `/admin`, a centered `max-w-6xl` `glass-chrome` workspace floats cleanly over the ambient mesh canvas for PDF ingestion, document/LCA inspection, user RBAC management, and audit logs.
3. **`z-20` Floating Top Nav Pill (`glass-pill`) & Drawers:**
   - Top bar: EcoLensAI mark, `Chat` / `Admin` (admin-only) segmented pill, **Live Context Fill Indicator** pill (with hover/click token breakdown popover), **New Session** reset, Light/Dark mode toggle, and Logout.
   - **Sources Drawer (`glass-chrome`):** Slides in smoothly when clicking any `[1]`, `[2]` inline citation badge, displaying report title, iPhone model, release year, page number, section, verbatim quoted snippet, and `https://` source link.
   - **Node State-Diff Inspector (`glass-chrome`):** Compact floating card in the bottom-right corner showing the selected/active node's `latency_ms` and JSON `state_diff` payload.

---

## 3. Color Palette & Theme Tokens (Light-First Apple PER + Dark Obsidian)

Light mode is the default (matching Apple Product Environmental Reports' bright porcelain + botanical eco feel), with a first-class Dark Obsidian mode toggled via `data-theme="dark"` on `<html>`. All text tokens meet **WCAG AA (`>= 4.5:1`)**.

| Token | Light Mode (Default) | Dark Mode (`data-theme="dark"`) | Usage |
| :--- | :--- | :--- | :--- |
| `--bg-canvas` | `#F5F7F6` | `#0B0F10` | Base viewport background |
| `--bg-mesh-a` | `rgba(16, 185, 129, 0.14)` | `rgba(16, 185, 129, 0.16)` | Ambient emerald radial glow |
| `--bg-mesh-b` | `rgba(14, 165, 233, 0.10)` | `rgba(56, 189, 248, 0.12)` | Ambient sky/clean-energy glow |
| `--glass-bg` | `rgba(255, 255, 255, 0.68)` | `rgba(22, 28, 30, 0.68)` | Floating chrome translucent fill |
| `--glass-bg-pill` | `rgba(255, 255, 255, 0.78)` | `rgba(30, 38, 41, 0.78)` | Top nav & floating pill fills |
| `--glass-border` | `rgba(255, 255, 255, 0.72)` | `rgba(255, 255, 255, 0.14)` | Hairline luminous outer border |
| `--glass-specular` | `rgba(255, 255, 255, 0.90)` | `rgba(255, 255, 255, 0.24)` | Top inner Fresnel highlight |
| `--surface-content` | `rgba(255, 255, 255, 0.92)` | `rgba(24, 30, 33, 0.92)` | Assistant cards, charts, tables (no blur) |
| `--text-primary` | `#0F172A` | `#F1F5F9` | Headings, body prose |
| `--text-secondary` | `#475569` | `#94A3B8` | Metadata, timestamps, axis labels |
| `--accent-eco` | `#059669` | `#34D399` | Primary brand, completed nodes, citations |
| `--accent-active` | `#0284C7` | `#38BDF8` | Active streaming node, focus rings |
| `--accent-warn` | `#D97706` | `#FBBF24` | Query rewrite loop, 70–85% context fill |
| `--accent-error` | `#DC2626` | `#F87171` | Blocked SSRF/errors, >85% context fill |

---

## 4. Liquid Glass Material Tiers (CSS Rules)

1. **`.glass-chrome` (Floating Chat Panel, Admin Panel, Drawers):**
   - `background: var(--glass-bg);`
   - `backdrop-filter: blur(24px) saturate(180%); -webkit-backdrop-filter: blur(24px) saturate(180%);`
   - `border: 1px solid var(--glass-border); border-radius: 24px;`
   - `box-shadow: 0 20px 50px rgba(15, 23, 42, 0.10), inset 0 1px 0.5px var(--glass-specular);`
2. **`.glass-pill` (Top Nav Bar, Context Fill Pill, Graph Controls, Citation Badges):**
   - `background: var(--glass-bg-pill);`
   - `backdrop-filter: blur(20px) saturate(190%); -webkit-backdrop-filter: blur(20px) saturate(190%);`
   - `border: 1px solid var(--glass-border); border-radius: 9999px;`
   - `box-shadow: 0 8px 24px rgba(15, 23, 42, 0.08), inset 0 1px 0.5px var(--glass-specular);`
3. **`.glass-node` (React Flow 7-Node Cards — No Heavy Blur Inside Pan/Zoom Canvas):**
   - Uses `background: var(--surface-content);` + specular inset top border + subtle tint + status ring so React Flow panning/zooming stays 60 FPS even with animated edges.
4. **`.surface-content` (Message Bubbles, Markdown Tables, Recharts, Admin Tables):**
   - `background: var(--surface-content);` with subtle `1px` border and **zero `backdrop-filter`**.

---

## 5. Live 7-Node Graph Motion & State Choreography

The full-page React Flow canvas continuously reflects backend SSE events (`node_started`, `node_completed`, `state_diff`, `tool_called`, `tool_result`):

| Node State | Visual Treatment | Edge & Camera Behavior |
| :--- | :--- | :--- |
| **`idle`** | Muted border, neutral icon, `opacity: 0.72` | Thin dashed edge |
| **`active`** | Luminous `--accent-active` 2px ring, soft outward pulse halo, subtle `scale(1.03)` spring transition | Incoming edge animates with flowing dashed stroke; React Flow gently `fitView` / `setCenter` toward active node (yields immediately if user pans/zooms) |
| **`completed`** | `--accent-eco` check badge + monospace `latency_ms` pill (e.g., `412 ms`) | Edge turns solid eco-green |
| **`rewriting`** | `--accent-warn` badge on `grade_relevance` → `classify_intent` edge (`Rewrite #1/#2`) | Amber animated loop edge |
| **`tool_calling`** | Spinning/active tool badge (`mcp-fetch`, `energy-charts`, `open-meteo`) inside `execute_tools` | Tool status chip updates on `tool_result` (`ok` / `blocked` / `error`) |
| **`error`** | `--accent-error` ring + sanitized error indicator | Stops edge animation cleanly |

---

## 6. Typography, Citations, Charts & Context Meter Specs

- **Typography:**
  - UI & Prose: `-apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", system-ui, sans-serif`
  - Metrics, CO2e, Latencies & JSON Diffs: `"SF Mono", ui-monospace, SFMono-Regular, Menlo, monospace` (`font-variant-numeric: tabular-nums`)
- **Inline `[n]` Citations:** Rendered as compact pill buttons (`[1]`, `[2]`) with `--accent-eco` tint; clicking opens/scrolls the **Sources Drawer** to that exact citation.
- **Recharts Visualizations:** Rendered inside `.surface-content` cards strictly after **Zod** validation of `chart_spec`, supporting `bar`, `grouped_bar`, `stacked_bar`, and `line`, with tabular-nums tooltips and explicit units (`kg CO2e`, `%`).
- **Live Context Fill Indicator:** Compact progress pill (`fill_pct%` of `9,500` turn budget) shifting from emerald (`< 70%`) → amber (`70–85%`) → coral (`> 85%`), with a popover showing exact `history_tokens`, `rag_tokens`, `tool_tokens`, and `output_tokens`.

---

## 7. Accessibility, Performance & Security Rules

1. **System Accessibility Media Queries (Mandatory):**
   - `@media (prefers-reduced-transparency: reduce)`: disable `backdrop-filter` across `.glass-chrome` and `.glass-pill`, falling back to opaque `--surface-content` with high-contrast `1px` borders.
   - `@media (prefers-reduced-motion: reduce)`: disable node pulse halos, animated React Flow edges, smooth transitions, and automatic camera panning.
   - `@media (prefers-contrast: more)`: strengthen borders and text contrast to exceed WCAG AA.
2. **Performance Guardrails:**
   - Maximum `3–5` simultaneous `backdrop-filter` regions visible at once.
   - Animate only GPU-composited `transform` and `opacity`.
   - Never apply `backdrop-filter` to individual chat messages inside scroll containers.
3. **Security Guardrails (Design-System Parity):**
   - Markdown rendered via `react-markdown` **without** `rehype-raw`; link renderer permits `https://` URLs only.
   - `chart_spec` validated with **Zod** before passing props to Recharts.
   - Access tokens held strictly in React memory (`Authorization: Bearer`); refresh relies on `HttpOnly` cookies (`credentials: "include"`).

---

## 8. Approved Lean Frontend Stack (Phase 4)

| Package | Role |
| :--- | :--- |
| `react` + `react-dom` + `typescript` + `vite` | SPA runtime & build (Node `22.22.3`) |
| `tailwindcss` (`@tailwindcss/vite`, v4) | Pure CSS Liquid Glass tokens & utilities |
| `@xyflow/react` | Full-page live 7-node LangGraph visualizer |
| `recharts` | Deterministic LCA comparison charts |
| `react-markdown` + `remark-gfm` | Safe grounded Markdown + tables (no `rehype-raw`) |
| `zod` | Runtime validation of SSE payloads & `chart_spec` |
| `lucide-react` | Thin SF-proportioned iconography (`strokeWidth={1.6}`) |
