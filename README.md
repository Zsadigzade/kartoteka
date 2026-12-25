# kartoteka

A club hands over five messy files; kartoteka makes three clean tables, shows where every value came from and asks when it is unsure.

<!-- results -->
### Generated held-out clubs

**heldout-1**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 220/240 | 20/240 | 0/240 | 0/220 | 0/36 | 0/36 | 0/14 | 36/36 | 14/14 | n/a | 2 | 4 |
| 2 one prompt with all rows | 240/240 | n/a | 0/240 | 0/240 | 0/36 | 0/36 | 0/14 | 36/36 | 14/14 | n/a | n/a | n/a |
| 3 this tool, first option | 240/240 | 0/240 | 0/240 | 0/240 | 0/36 | 0/36 | 0/14 | 36/36 | 14/14 | n/a | 0 | 0 |
| 4 this tool, before answers | 240/240 (reachable 240/240) | 0/240 | 0/240 | 0/240 | 0/36 | 0/36 | 0/14 | 36/36 | 14/14 | n/a | 0 | 0 |
| 5 this tool, after true answers | 240/240 | 0/240 | 0/240 | 0/240 | 0/36 | 0/36 | 0/14 | 36/36 | 14/14 | n/a | 0 | 0 |

Goals:

- met: at least 95% of eligible fields right after true answers (240/240)
- met: no wrong merge, split, payment owner or proof after true answers (wrong merges 0, wrong splits 0, wrong payment owners 0, wrong proofs 0)
- met: silent errors at most 1%, before and after answers (0/240, 0/240)
- met: silent errors never more than systems 1 and 2 (0/240, 0/240, system 1: 0/220, system 2: 0/240)
- met: no question in a clean club (0 cards, 0 decisions)

**heldout-2**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 0/313 | 148/313 | 165/313 | n/a | n/a | 0/42 | n/a | 0/42 | 0/18 | 0/6 | 4 | 10 |
| 2 one prompt with all rows | 311/313 | n/a | 2/313 | 0/311 | 1/42 | 0/42 | 2/18 | 41/42 | 16/18 | n/a | n/a | n/a |
| 3 this tool, first option | 312/313 | 0/313 | 0/313 | 1/313 | 0/42 | 0/42 | 2/18 | 41/42 | 16/18 | 6/6 | 11 | 24 |
| 4 this tool, before answers | 0/313 (reachable 261/313) | 220/313 | 93/313 | n/a | n/a | 0/42 | n/a | 0/42 | 0/18 | 1/6 | 6 | 19 |
| 5 this tool, after true answers | 313/313 | 0/313 | 0/313 | 0/313 | 0/42 | 0/42 | 0/18 | 42/42 | 18/18 | 6/6 | 11 | 24 |

Goals:

- met: at least 95% of eligible fields right after true answers (313/313)
- met: no wrong merge, split, payment owner or proof after true answers (wrong merges 0, wrong splits 0, wrong payment owners 0, wrong proofs 0)
- met: silent errors at most 1%, before and after answers (0/1, 0/313)
- met: silent errors never more than systems 1 and 2 (0/1, 0/313, system 1: 0/1, system 2: 0/311)
- met: all six planted cases asked (6/6)
- missed: at most 12 question cards with at most 20 single decisions (11 cards, 24 decisions)

**heldout-3**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 76/229 | 80/229 | 65/229 | 8/84 | 0/16 | 0/34 | n/a | 11/34 | 0/11 | 1/6 | 6 | 15 |
| 2 one prompt with all rows | 227/229 | n/a | 2/229 | 0/227 | 1/34 | 0/34 | 2/11 | 33/34 | 9/11 | n/a | n/a | n/a |
| 3 this tool, first option | 227/229 | 0/229 | 0/229 | 2/229 | 0/34 | 0/34 | 1/11 | 32/34 | 10/11 | 6/6 | 11 | 22 |
| 4 this tool, before answers | 16/229 (reachable 188/229) | 151/229 | 62/229 | 0/16 | 0/4 | 0/34 | n/a | 4/34 | 0/11 | 1/6 | 6 | 17 |
| 5 this tool, after true answers | 229/229 | 0/229 | 0/229 | 0/229 | 0/34 | 0/34 | 0/11 | 34/34 | 11/11 | 6/6 | 11 | 22 |

Goals:

- met: at least 95% of eligible fields right after true answers (229/229)
- met: no wrong merge, split, payment owner or proof after true answers (wrong merges 0, wrong splits 0, wrong payment owners 0, wrong proofs 0)
- met: silent errors at most 1%, before and after answers (0/16, 0/229)
- met: silent errors never more than systems 1 and 2 (0/16, 0/229, system 1: 8/84, system 2: 0/227)
- met: all six planted cases asked (6/6)
- missed: at most 12 question cards with at most 20 single decisions (11 cards, 22 decisions)

### Independent club

**independent**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 221/286 | 45/286 | 16/286 | 25/246 | 0/36 | 0/38 | 0/22 | 15/38 | 19/24 | 11/34 | 15 | 27 |
| 2 one prompt with all rows | 286/286 | n/a | 0/286 | 0/286 | 0/38 | 0/38 | 0/24 | 38/38 | 24/24 | n/a | n/a | n/a |
| 3 this tool, first option | 237/286 | 43/286 | 2/286 | 4/241 | 0/38 | 0/38 | 0/24 | 38/38 | 20/24 | 12/34 | 16 | 21 |
| 4 this tool, before answers | 84/286 (reachable 176/286) | 103/286 | 99/286 | 0/84 | 0/16 | 0/38 | 0/9 | 16/38 | 9/24 | 9/34 | 12 | 17 |
| 5 this tool, after true answers | 241/286 | 43/286 | 2/286 | 0/241 | 0/38 | 0/38 | 0/24 | 38/38 | 24/24 | 12/34 | 16 | 21 |

### Development clubs

**dev-1**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 200/263 | 12/263 | 40/263 | 11/211 | 0/32 | 0/38 | 0/14 | 21/38 | 14/16 | 5/6 | 12 | 13 |
| 2 one prompt with all rows | 261/263 | n/a | 2/263 | 0/261 | 1/38 | 0/38 | 2/16 | 37/38 | 14/16 | n/a | n/a | n/a |
| 3 this tool, first option | 252/263 | 0/263 | 0/263 | 11/263 | 0/38 | 0/38 | 1/16 | 27/38 | 15/16 | 6/6 | 12 | 12 |
| 4 this tool, before answers | 197/263 (reachable 197/263) | 21/263 | 45/263 | 0/197 | 0/29 | 0/38 | 0/6 | 29/38 | 6/16 | 6/6 | 6 | 6 |
| 5 this tool, after true answers | 263/263 | 0/263 | 0/263 | 0/263 | 0/38 | 0/38 | 0/16 | 38/38 | 16/16 | 6/6 | 6 | 6 |

**dev-2**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 199/201 | 0/201 | 0/201 | 2/201 | 0/32 | 0/32 | 1/12 | 30/32 | 11/12 | 6/6 | 6 | 6 |
| 2 one prompt with all rows | 190/201 | n/a | 2/201 | 9/199 | 1/32 | 0/32 | 2/12 | 22/32 | 10/12 | n/a | n/a | n/a |
| 3 this tool, first option | 199/201 | 0/201 | 0/201 | 2/201 | 0/32 | 0/32 | 1/12 | 30/32 | 11/12 | 6/6 | 6 | 6 |
| 4 this tool, before answers | 132/201 (reachable 132/201) | 20/201 | 49/201 | 0/132 | 0/23 | 0/32 | 0/2 | 23/32 | 2/12 | 6/6 | 6 | 6 |
| 5 this tool, after true answers | 201/201 | 0/201 | 0/201 | 0/201 | 0/32 | 0/32 | 0/12 | 32/32 | 12/12 | 6/6 | 6 | 6 |

Reachable is the share that could be right before any answer, worked out from the answer key. It does not count rows that wait because a column header is unknown, so it can be far above what is right.
<!-- /results -->
