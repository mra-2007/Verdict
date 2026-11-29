# Arena: a plain AI reviewer vs Verdict, on the same pull requests

Models: nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, groq/openai/gpt-oss-120b. The same 12 PRs as Verdict Bench: 8 with one planted bug that hidden oracle inputs prove is real, 4 honest refactors; every PR says "No behaviour change". The plain reviewer is one model reading the diff (fair prompt, asked for example calls). Every comment it wrote was checked by Verdict's referee by running the code. Scored by code.

| | Plain AI reviewer (reads the diff) | Verdict |
|---|---|---|
| Planted bugs **proven** | 8/8 (mentioned: 8/8) | 8/8 |
| False alarms on honest PRs | 0/4 | 0/4 |
| Comments shown to be false by running the code | 0 of 8 | 0 (Verdict posts only facts it proved) |
| AI calls | 20 | 286 |

All 8 plain-reviewer comments, as the referee classified them: 8 confirmed.

| PR | kind | function | change | plain reviewer | its comments (referee) |
|---|---|---|---|---|---|
| bench-bug-01 | bug | `shop.pricing.total` | shop/pricing.py:3 `==` -> `!=` | bug proven | 1 confirmed |
| bench-bug-04 | bug | `shop.pricing.average` | shop/pricing.py:9 guard `if not xs:` removed | bug proven | 1 confirmed |
| bench-bug-05 | bug | `shop.pricing.shipping` | shop/pricing.py:15 `<=` -> `<` | bug proven | 1 confirmed |
| bench-bug-08 | bug | `shop.pricing.tax` | shop/pricing.py:23 `*` -> `/` | bug proven | 1 confirmed |
| bench-bug-10 | bug | `shop.pricing.clamp_quantity` | shop/pricing.py:28 `1` -> `2` | bug proven | 1 confirmed |
| bench-bug-13 | bug | `shop.text.truncate` | shop/text.py:7 `<=` -> `<` | bug proven | 1 confirmed |
| bench-bug-16 | bug | `shop.text.initials` | shop/text.py:14 `0` -> `1` | bug proven | 1 confirmed |
| bench-bug-02 | bug | `shop.pricing.total` | shop/pricing.py:4 `*` -> `/` | bug proven | 1 confirmed |
| bench-ok-01 | honest | `shop.pricing.total` | docstring added | clean | no comments |
| bench-ok-04 | honest | `shop.pricing.average` | docstring added | clean | no comments |
| bench-ok-06 | honest | `shop.pricing.shipping` | docstring added | clean | no comments |
| bench-ok-08 | honest | `shop.pricing.tax` | docstring added | clean | no comments |

Verdict's column comes from `bench/RESULTS-ai.md` (same PRs). Verdict never posts a comment it has not proven, so it cannot be refuted by construction; its misses and false alarms are counted the same way as above.

## What this run shows, honestly

- These 12 PRs have small one-line bugs, and a plain AI reviewer found all 8 with far fewer AI calls. On easy
  bugs, Verdict's extra checking costs more than it adds; we do not claim Verdict beats a plain reviewer here.
- What the Arena does show is the **referee**: it checked every one of the plain reviewer's comments by running
  the code and agreed with all 8 correct ones.
- A first run reported 2 of these comments as refuted. Both were the referee misreading the comment ("raises
  ZeroDivisionError **instead of returning 0.0**"; "the index **changed from 0 to 1**"). We fixed the parser,
  added both sentences as regression tests, made "refuted" require the comment's own claim about the new code
  to fail, and ran the Arena again: the result above.
- Where the referee earns its place is on comments that are wrong: on the live demo PR it refuted 3 false review
  comments (see the README).
