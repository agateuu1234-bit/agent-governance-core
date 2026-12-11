---
name: dep-skill
version: 1.0.0
description: Skill declaring a missing dependency for E02 negative test.
requires:
  - missing-dep@1.0.0
compatible_harnesses:
  - agy
  - omp
  - codex
---
# Dependent Skill (Missing Dep Fixture)

Token: `CANARY_DEP_SKILL`
Requires `missing-dep@1.0.0` which does not exist in the central library.
