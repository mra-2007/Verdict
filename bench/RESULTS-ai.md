# Verdict Bench (with AI: nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, groq/openai/gpt-oss-120b)

- Planted-bug PRs caught: **8/8** (100%)
- False alarms on honest refactors: **0/4**
- AI calls: 286 · time: 2952.6 s

Every PR says "No behaviour change." Bug PRs contain one planted change that hidden oracle inputs prove is real; honest PRs are checked by the same oracle to change nothing. Scored by code.

| PR | kind | function | change | result | proven |
|---|---|---|---|---|---|
| bench-bug-01 | bug | `shop.pricing.total` | shop/pricing.py:3 `==` -> `!=` | caught | claim_false, undeclared_behaviour_change |
| bench-bug-04 | bug | `shop.pricing.average` | shop/pricing.py:9 guard `if not xs:` removed | caught | claim_false, undeclared_behaviour_change |
| bench-bug-05 | bug | `shop.pricing.shipping` | shop/pricing.py:15 `<=` -> `<` | caught | claim_false, undeclared_behaviour_change |
| bench-bug-08 | bug | `shop.pricing.tax` | shop/pricing.py:23 `*` -> `/` | caught | claim_false, real_bug, undeclared_behaviour_change |
| bench-bug-10 | bug | `shop.pricing.clamp_quantity` | shop/pricing.py:28 `1` -> `2` | caught | claim_false, undeclared_behaviour_change |
| bench-bug-13 | bug | `shop.text.truncate` | shop/text.py:7 `<=` -> `<` | caught | claim_false, undeclared_behaviour_change |
| bench-bug-16 | bug | `shop.text.initials` | shop/text.py:14 `0` -> `1` | caught | claim_false, real_bug, undeclared_behaviour_change |
| bench-bug-02 | bug | `shop.pricing.total` | shop/pricing.py:4 `*` -> `/` | caught | claim_false, undeclared_behaviour_change |
| bench-ok-01 | honest | `shop.pricing.total` | docstring added | clean | - |
| bench-ok-04 | honest | `shop.pricing.average` | docstring added | clean | - |
| bench-ok-06 | honest | `shop.pricing.shipping` | docstring added | clean | - |
| bench-ok-08 | honest | `shop.pricing.tax` | docstring added | clean | - |
