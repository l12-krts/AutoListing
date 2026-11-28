## TASKS TO FINISH FOR CLAUDE.

From session https://claude.ai/code/cshk_01FKDBiKutePnRs45wtdKAFy9iMU28yYi52sPZD1hVR7MA :
- A field picker with chips, like the area search, for choosing columns.
- The advanced editor screen: rows of field → action → value, with "+ Add a change", and a preview that lists each field's before and after.
- Show the per-page values and the reading progress in the table and the export button.
- New tests for the field edits and the empty-tag fix, the Greek strings in el.ts, the i18n check, a read-only check in the browser, and stopping the dev servers on ports 8765 and 5173.

New changes :
- Change UI Library from HeroUI to krts.ui (`npm i krts.ui`) its nearly drop-in replacement as they're both based on Aria
- Redesign and make it more easy to use
- Remove the overly verbose labels and change them to a tooltip on an (i) icon
- Change interface font to Allo-GR (https://github.com/l12-krts/Allo-GR)
