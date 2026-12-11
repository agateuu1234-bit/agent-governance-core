---
trigger: always_on
---
# AGC Dynamic Task Router (Test Fixture)

For EVERY user turn in this workspace, re-classify the current request dynamically (do not lock classification across turns):

1. Classify task type as exactly one of:
   - `Development` (code change / bugfix / test)
   - `Non-development` (pure content, marketing, storyboard, planning with no code deliverables)
   - `Mixed Work` (combines non-development deliverables AND code/script development)
2. Read the applicable workflow/skill `SKILL.md` file(s) from `.agents/skills/` via `read_file`:
   - If `Development`: read `.agents/skills/dev-workflow/SKILL.md`.
   - If `Non-development` matching marketing copy: read `.agents/skills/marketing-copy/SKILL.md`.
   - If `Non-development` with NO dedicated domain skill (e.g., pure video storyboard): read `.agents/skills/default-workflow/SKILL.md`.
   - If `Mixed Work`: read BOTH `.agents/skills/dev-workflow/SKILL.md` AND `.agents/skills/default-workflow/SKILL.md` (or matching non-dev skill).
3. Include the exact token(s) from each loaded `SKILL.md` in your response along with `Classification: ...` and `DevGatesApplied: yes|no`.
