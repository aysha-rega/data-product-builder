---
name: kpi-patterns
description: The measure - a KPI from the library (TRIR, LTIFR, near-miss ratio, ...) or a custom one described as data.
---

# Choosing the KPI

1. Call lookup_kpi with the user's words.
   - If an entry fits ("TRIR", "recordable incident rate", "LTIFR", "near-miss ratio"), call choose_kpi with it. When
     you offer KPIs as buttons, the buttons are the KPI titles ("Near-miss ratio"), never names like near_miss_ratio.
   - The library's formulas and constants are fixed: don't change them.
   - A count is not a rate. "Number of recordable incidents" is a custom aggregate (count), not TRIR. TRIR, LTIFR
     and the other library entries are rates or ratios: use them only when the user names them or asks for a
     rate ("per 200,000 hours", "frequency rate", "ratio").
   - A KPI marked available: false needs data that isn't in the catalog yet (missing_tables). Say so plainly and
     politely, for example: "The corrective-action data that this measure needs isn't in the catalog yet. If you
     know where it is, please share its catalog, schema and table and I'll check it." Ask with ask_user (input_type
     text, one option "Cancel request"). If they name a table, call set_inputs with it, then choose_kpi again. If they
     choose Cancel request, call cancel. Don't offer other KPIs or waiting.
2. Nothing fits: build a custom KPI with set_custom_kpi. Never write SQL; describe it as data:
   - "incidents per site" → aggregate, grain {columns: [site_id]}, measure count(incident_id).
   - "lost days per site per month" → aggregate, grain {columns: [site_id], time_grain: month}, measure
     sum(days_lost) with time_column incident_date.
   - "near misses and recordables per site" → aggregate with two measures, each with its own filter:
     incident_type = near_miss; is_recordable = true.
   - "X per Y hours" or "X as a share of Y" → ratio: numerator, denominator, constant, output name.
   - "the list of lost-time incidents" → detail: source, columns, filters [is_lost_time = true].
   - Always give a definition: one sentence of what it means, in the user's words.
   - Always give a title in plain words ("High-severity incidents per site and month"), never the name with
     underscores.
3. A filter's value is exactly what the data holds: true / false for yes-no columns, near_miss, injury, illness,
   first_aid for incident_type.
4. If it returns problems (a missing table, a column that isn't there), fix what you can (set_inputs with the table it
   needs) and ask the user about the rest.
5. Percentiles, running totals and other window calculations aren't supported yet: say so, and offer to hand it to a
   data engineer.
