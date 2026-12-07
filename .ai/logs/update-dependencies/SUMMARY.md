# Dependency update summary

**Last run:** 2026-12-07T005742Z on branch feat/init-nemo, level all
**Result:** 3 upgraded, 1 needs a person
**Checks:** make check-all passed, pnpm test passed
**Full log:** [runs/2026-12-07T005742Z.md](runs/2026-12-07T005742Z.md)

## Needs a person

| Item           | What happened                                                                                          | What to decide                                                         |
| -------------- | ------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------- |
| typescript 6.x -> 7.0.2 | Not upgraded. `typescript-eslint` needs `<6.1.0` and `ts-jest` needs `<7` | Wait for releases of both that support TypeScript 7, then upgrade |
