# Dependency update summary

**Last run:** 2026-12-02T052907Z on branch `feat/init-nemo`, level `all`
**Result:** 4 upgraded, 1 needs a person
**Checks:** make check-all passed, pnpm test passed
**Full log:** [runs/2026-12-02T052907Z.md](runs/2026-12-02T052907Z.md)

## Needs a person

| Item                   | What happened                                                                                                       | What to decide                                                           |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| typescript 6.0.3 -> 7.0.2 | Not attempted. `ts-jest` needs `typescript <7` and `typescript-eslint` needs `<6.1.0`, so peer dependencies block it. | Wait for both to support TypeScript 7, or replace them. Nothing to do now. |
