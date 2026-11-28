# Verdict Bench (code only, no AI)

- Planted-bug PRs caught: **14/16** (88%)
- False alarms on honest refactors: **0/10**
- AI calls: 0 · time: 79.6 s

Every PR says "No behaviour change." Bug PRs contain one planted change that hidden oracle inputs prove is real; honest PRs are checked by the same oracle to change nothing. Scored by code.

| PR | kind | function | change | result | proven |
|---|---|---|---|---|---|
| bench-bug-01 | bug | `shop.pricing.total` | shop/pricing.py:3 `==` -> `!=` | caught | undeclared_behaviour_change |
| bench-bug-04 | bug | `shop.pricing.average` | shop/pricing.py:9 guard `if not xs:` removed | caught | undeclared_behaviour_change |
| bench-bug-05 | bug | `shop.pricing.shipping` | shop/pricing.py:15 `<=` -> `<` | caught | undeclared_behaviour_change |
| bench-bug-08 | bug | `shop.pricing.tax` | shop/pricing.py:23 `*` -> `/` | caught | undeclared_behaviour_change |
| bench-bug-10 | bug | `shop.pricing.clamp_quantity` | shop/pricing.py:28 `1` -> `2` | caught | undeclared_behaviour_change |
| bench-bug-13 | bug | `shop.text.truncate` | shop/text.py:7 `<=` -> `<` | missed | - |
| bench-bug-16 | bug | `shop.text.initials` | shop/text.py:14 `0` -> `1` | caught | undeclared_behaviour_change |
| bench-bug-02 | bug | `shop.pricing.total` | shop/pricing.py:4 `*` -> `/` | missed | - |
| bench-bug-06 | bug | `shop.pricing.shipping` | shop/pricing.py:19 `+` -> `-` | caught | undeclared_behaviour_change |
| bench-bug-09 | bug | `shop.pricing.tax` | shop/pricing.py:23 `2` -> `3` | caught | undeclared_behaviour_change |
| bench-bug-11 | bug | `shop.pricing.clamp_quantity` | shop/pricing.py:27 guard `if q < 1:` removed | caught | undeclared_behaviour_change |
| bench-bug-14 | bug | `shop.text.truncate` | shop/text.py:9 `-` -> `+` | caught | undeclared_behaviour_change |
| bench-bug-03 | bug | `shop.pricing.total` | shop/pricing.py:5 `2` -> `3` | caught | undeclared_behaviour_change |
| bench-bug-07 | bug | `shop.pricing.shipping` | shop/pricing.py:15 `0` -> `1` | caught | undeclared_behaviour_change |
| bench-bug-12 | bug | `shop.pricing.clamp_quantity` | shop/pricing.py:29 guard `if q > max_q:` removed | caught | undeclared_behaviour_change |
| bench-bug-15 | bug | `shop.text.truncate` | shop/text.py:9 `3` -> `4` | caught | undeclared_behaviour_change |
| bench-ok-01 | honest | `shop.pricing.total` | docstring added | clean | - |
| bench-ok-04 | honest | `shop.pricing.average` | docstring added | clean | - |
| bench-ok-06 | honest | `shop.pricing.shipping` | docstring added | clean | - |
| bench-ok-08 | honest | `shop.pricing.tax` | docstring added | clean | - |
| bench-ok-10 | honest | `shop.pricing.clamp_quantity` | docstring added | clean | - |
| bench-ok-12 | honest | `shop.text.slugify` | docstring added | clean | - |
| bench-ok-15 | honest | `shop.text.truncate` | docstring added | clean | - |
| bench-ok-17 | honest | `shop.text.initials` | docstring added | clean | - |
| bench-ok-02 | honest | `shop.pricing.total` | local `value` renamed | clean | - |
| bench-ok-05 | honest | `shop.pricing.average` | return value extracted | clean | - |
