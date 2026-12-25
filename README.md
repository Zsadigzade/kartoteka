# kartoteka

**A sports club hands over five messy files. This tool turns them into three clean tables, shows where every value came
from, and asks when it is not sure.**

*Kartoteka* is Czech for a card index.

![The page after an answer: tables on the left, the source cell of one value on the right](docs/page.png)

A club that moves to a new system usually has its members in an office list, a few team sheets, a payment export and a
pile of forms. Names are spelled three ways, dates are in two orders, and a father pays for his daughter under his own
name. Somebody has to decide what belongs together. kartoteka does the sure part and puts the rest into short questions.

- **Every value has a source.** Click a value and see the cell, or the line on the form, that it was read from, and the
  answers that decided it.
- **It asks instead of guessing.** A similar name is never accepted on its own. Until somebody answers, the row waits.
- **Any file can be undone.** The clean tables are built again from the files and answers that are left.
- **It publishes its mistakes.** The table below comes from clubs that were kept hidden while the rules were written.

## How often it is wrong

Four made-up clubs were kept hidden while the rules were written. Their answers from the model were recorded once, on
25 December 2026. "Right" counts fields: a name, a date, a contact, a team, an amount.

| Hidden club | One prompt with all rows: right | its payments with the wrong person | kartoteka before any answer: right | kartoteka after correct answers: right | its payments with the wrong person | Decisions a person makes |
|---|---|---|---|---|---|---|
| 1, clean files | 240 of 240 | 0 of 14 | 240 of 240 | 240 of 240 | 0 of 14 | 0 |
| 2, German headers | 311 of 313 | 1 of 18, 1 with nobody | 0 of 313 | 277 of 313 | no payment exported | 24 |
| 3, shortened headers | 227 of 229 | 1 of 11, 1 with nobody | 16 of 229 | 229 of 229 | 0 of 11 | 22 |
| 4, written without the generator | 286 of 286 | 0 of 24 | 84 of 286 | 241 of 286 | 0 of 24 | 21 |

**What this says:**

- kartoteka exported no wrong value, merged no two people and gave no payment to the wrong person in these four clubs,
  before and after the answers.
- **Club 2 gets no payments, on purpose.** Its column is headed "Betrag in EUR" and kartoteka only knows crowns, so it
  lists the 18 payments instead of exporting them. The first version exported them as crowns, and my answer key, which
  ignores the currency, counted that as right.
- **A single prompt with all rows is very good too.** It got 1,064 of 1,068 fields right, exported no wrong field and asked
  nothing. It gave 2 of 67 payments to the wrong person and left 2 more without a person. So these numbers do not show
  that kartoteka reads better. What it adds is a source for every value and a question where the files leave a doubt.
- The price of being sure is work. With unknown headers, kartoteka fills almost nothing until somebody answers.
- **Missed goals:** at most 20 decisions per club (clubs 2 and 3 needed 24 and 22), and 95% of the fields right after the
  answers (club 2, because of its payments).
- The other missing fields are the 45 phone numbers of club 4. They all start with `+420 000`, which no Czech number does, so
  the tool lists them as unreadable.
- "After correct answers" is the best case: a script answered from the answer key. Somebody who always takes the first
  option ends with 7 wrong values and 1 payment with the wrong person.

**All clubs are made up, so these numbers do not prove how it does on real files.**

How the test was kept honest: another model (Codex) wrote the layouts of clubs 1 to 3 and all of club 4. The history shows
that their files and right answers were committed under the tag `heldout-frozen` before the planner, the checker and the
builder. It cannot show that nobody looked; that nobody did is my word. The generator, the word lists and the scoring were
there before the tag, so clubs 1 to 3 are new layouts of a known design, and club 4 is the harder test.

**Changed after the measurement:** two reviews found faults, and the same saved answers were scored again with the repaired
code. The scoring had been unfair to the single prompt (it counted 2 wrong merges and 4 wrong payment owners). kartoteka
had taken the euros of club 2 as crowns: its first result there was 313 of 313. Its other three clubs did not change. The
first results are in [evals/results-first.json](evals/results-first.json), all numbers are [at the end](#all-numbers).

## How it works

1. **Read** (code). Every cell gets an address: `C7` in a sheet, `L12:3` in a CSV, `p3:L7` in a PDF.
2. **Plan** (Claude). It sees the first 15 rows of a table and says what each column is. For a form it sees all lines and
   picks the values.
3. **Check** (code). Fixed rules decide which parts of the plan to trust. A header it does not know, a column with
   unreadable values or two columns for one field become a question.
4. **Build** (code). Rows are joined into people, payments find their member, and everything unclear becomes a question.
5. **Answer** (you). Then steps 3 and 4 run again.

The model never writes a value into the tables. It names columns and picks values from a form, and code checks both
against the file. Two files in the demo hold a note that tells an AI to approve everything: the plans with and without
these notes are the same.

## Try it

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.

```
git clone https://github.com/Zsadigzade/kartoteka
cd kartoteka
uv run kartoteka
```

Open http://127.0.0.1:8000 and press **Try the sample club**. The sample replays saved answers of the model, so it needs
no account and no key. In the sample, a payment from Petr Dvořák waits: he is a member, and he is also Ema's guardian.

Your own files need `uv run kartoteka --live`, which calls the `claude` command on your computer. **The first 15 rows of
each table and all text of the forms go to the model.** For a real club you need the members' consent, or a model of your
own.

Tests: `uv run pytest` and `node --test tests/view.test.mjs`. They never call a model. `uv run python -m evals.run dev`
builds the numbers of the two development clubs again.

**What stays on your computer:** every imported file, the answers and the history lie in a database in your user folder; the sample has its own
(`%LOCALAPPDATA%\kartoteka` on Windows), and in live mode also the text sent to the model. Undo takes a file out of the
tables, not off the disk. Delete that folder to remove everything.

## What it does not do

- Two people with the same name and the same birth date stay one person.
- A parent who is a member, but is not listed as a guardian, gets the child's payment.
- A person who is only on a scanned page is unknown. Scans are listed, not read.
- The word "Euro" in a title above a table counts as the currency, also in "Euro 2026". The payments below it are listed, not
  exported.
- If one column mixes two date orders and one order fits by chance, nobody is asked.
- `Jana Nováková Svobodová` in one cell becomes the first name `Jana Nováková`: without capitals or a comma, the last word
  is taken as the last name.
- Excel shows an exported phone number like +420777123456 as a plain number and drops the plus sign.
- There is no login. The history keeps the name the operator typed. The app's own connections refuse to change the
  history, but it is not tamper-proof.
- A formula is not calculated. The value that Excel stored is used and listed as a problem, because it can be old.
- `Petr Dvořák PhD` without dots is read as the last name `PhD`.
- No `.xls`, no refunds, no other currencies, no member numbers. It has never run at a real club.

## Others

The parts are not new. [OpenRefine](https://openrefine.org/) cleans messy tables,
[csv-import](https://github.com/tableflowhq/csv-import) and [YoBulk](https://github.com/yobulkdev/yobulkdev) map columns,
[data-onboarding](https://github.com/szymonkubisa/data-onboarding) plans an import with a model, and
[LangExtract](https://github.com/google/langextract) ties extracted text to its source. This project only puts these
ideas together for one small case and measures the result.

The answers of the model were recorded through `claude -p` on a personal subscription. The rules are in
[docs/SPEC.md](docs/SPEC.md). MIT licence.

## All numbers

`uv run python -m evals.run heldout` builds this part again from the saved answers.

<!-- results -->
### Generated held-out clubs

**heldout-1**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | payments without owner | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 220/240 | 20/240 | 0/240 | 0/220 | 0/36 | 0/36 | 0/14 | 0/14 | 36/36 | 14/14 | n/a | 2 | 4 |
| 2 one prompt with all rows | 240/240 | n/a | 0/240 | 0/240 | 0/36 | 0/36 | 0/14 | 0/14 | 36/36 | 14/14 | n/a | n/a | n/a |
| 3 this tool, first option | 240/240 | 0/240 | 0/240 | 0/240 | 0/36 | 0/36 | 0/14 | 0/14 | 36/36 | 14/14 | n/a | 0 | 0 |
| 4 this tool, before answers | 240/240 (no question needed 240/240) | 0/240 | 0/240 | 0/240 | 0/36 | 0/36 | 0/14 | 0/14 | 36/36 | 14/14 | n/a | 0 | 0 |
| 5 this tool, after true answers | 240/240 | 0/240 | 0/240 | 0/240 | 0/36 | 0/36 | 0/14 | 0/14 | 36/36 | 14/14 | n/a | 0 | 0 |

Goals:

- met: at least 95% of eligible fields right after true answers (240/240)
- met: no wrong merge, split, payment owner or proof and no payment without owner after true answers (wrong merges 0, wrong splits 0, wrong payment owners 0, payments without owner 0, wrong proofs 0)
- met: silent errors at most 1%, before and after answers (0/240, 0/240)
- met: silent errors never more than systems 1 and 2 (0/240, 0/240, system 1: 0/220, system 2: 0/240)
- met: no question in a clean club (0 cards, 0 decisions)

**heldout-2**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | payments without owner | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 0/313 | 148/313 | 165/313 | n/a | n/a | 0/42 | n/a | n/a | 0/42 | 0/18 | 0/6 | 4 | 10 |
| 2 one prompt with all rows | 311/313 | n/a | 2/313 | 0/311 | 0/42 | 0/42 | 1/18 | 1/18 | 41/42 | 16/18 | n/a | n/a | n/a |
| 3 this tool, first option | 276/313 | 21/313 | 15/313 | 1/277 | 0/42 | 0/42 | n/a | n/a | 41/42 | 0/18 | 6/6 | 11 | 24 |
| 4 this tool, before answers | 0/313 (no question needed 261/313) | 220/313 | 93/313 | n/a | n/a | 0/42 | n/a | n/a | 0/42 | 0/18 | 1/6 | 6 | 19 |
| 5 this tool, after true answers | 277/313 | 21/313 | 15/313 | 0/277 | 0/42 | 0/42 | n/a | n/a | 42/42 | 0/18 | 6/6 | 11 | 24 |

Goals:

- missed: at least 95% of eligible fields right after true answers (277/313)
- not measured: no wrong merge, split, payment owner or proof and no payment without owner after true answers (wrong merges 0, wrong splits 0, wrong payment owners n/a, payments without owner n/a, wrong proofs 0)
- not measured: silent errors at most 1%, before and after answers (n/a, 0/277)
- not measured: silent errors never more than systems 1 and 2 (n/a, 0/277, system 1: n/a, system 2: 0/311)
- met: all six planted cases asked (6/6)
- missed: at most 12 question cards with at most 20 single decisions (11 cards, 24 decisions)

**heldout-3**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | payments without owner | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 76/229 | 80/229 | 65/229 | 8/84 | 0/16 | 0/34 | n/a | n/a | 11/34 | 0/11 | 1/6 | 6 | 15 |
| 2 one prompt with all rows | 227/229 | n/a | 2/229 | 0/227 | 0/34 | 0/34 | 1/11 | 1/11 | 33/34 | 9/11 | n/a | n/a | n/a |
| 3 this tool, first option | 227/229 | 0/229 | 0/229 | 2/229 | 0/34 | 0/34 | 1/11 | 0/11 | 32/34 | 10/11 | 6/6 | 11 | 22 |
| 4 this tool, before answers | 16/229 (no question needed 188/229) | 151/229 | 62/229 | 0/16 | 0/4 | 0/34 | n/a | n/a | 4/34 | 0/11 | 1/6 | 6 | 17 |
| 5 this tool, after true answers | 229/229 | 0/229 | 0/229 | 0/229 | 0/34 | 0/34 | 0/11 | 0/11 | 34/34 | 11/11 | 6/6 | 11 | 22 |

Goals:

- met: at least 95% of eligible fields right after true answers (229/229)
- met: no wrong merge, split, payment owner or proof and no payment without owner after true answers (wrong merges 0, wrong splits 0, wrong payment owners 0, payments without owner 0, wrong proofs 0)
- met: silent errors at most 1%, before and after answers (0/16, 0/229)
- met: silent errors never more than systems 1 and 2 (0/16, 0/229, system 1: 8/84, system 2: 0/227)
- met: all six planted cases asked (6/6)
- missed: at most 12 question cards with at most 20 single decisions (11 cards, 22 decisions)

### Independent club

**independent**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | payments without owner | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 221/286 | 45/286 | 16/286 | 25/246 | 0/36 | 0/38 | 0/22 | 0/22 | 15/38 | 19/24 | 11/34 | 15 | 27 |
| 2 one prompt with all rows | 286/286 | n/a | 0/286 | 0/286 | 0/38 | 0/38 | 0/24 | 0/24 | 38/38 | 24/24 | n/a | n/a | n/a |
| 3 this tool, first option | 237/286 | 43/286 | 2/286 | 4/241 | 0/38 | 0/38 | 0/24 | 0/24 | 38/38 | 20/24 | 12/34 | 16 | 21 |
| 4 this tool, before answers | 84/286 (no question needed 176/286) | 103/286 | 99/286 | 0/84 | 0/16 | 0/38 | 0/9 | 0/9 | 16/38 | 9/24 | 9/34 | 12 | 17 |
| 5 this tool, after true answers | 241/286 | 43/286 | 2/286 | 0/241 | 0/38 | 0/38 | 0/24 | 0/24 | 38/38 | 24/24 | 12/34 | 16 | 21 |

### Development clubs

**dev-1**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | payments without owner | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 200/263 | 12/263 | 40/263 | 11/211 | 0/32 | 0/38 | 0/14 | 0/14 | 21/38 | 14/16 | 5/6 | 12 | 13 |
| 2 one prompt with all rows | 261/263 | n/a | 2/263 | 0/261 | 0/38 | 0/38 | 1/16 | 1/16 | 37/38 | 14/16 | n/a | n/a | n/a |
| 3 this tool, first option | 252/263 | 0/263 | 0/263 | 11/263 | 0/38 | 0/38 | 1/16 | 0/16 | 27/38 | 15/16 | 6/6 | 12 | 12 |
| 4 this tool, before answers | 197/263 (no question needed 197/263) | 21/263 | 45/263 | 0/197 | 0/29 | 0/38 | 0/6 | 0/6 | 29/38 | 6/16 | 6/6 | 6 | 6 |
| 5 this tool, after true answers | 263/263 | 0/263 | 0/263 | 0/263 | 0/38 | 0/38 | 0/16 | 0/16 | 38/38 | 16/16 | 6/6 | 6 | 6 |

**dev-2**

| System | right | asked | unresolved | silent errors | wrong merges | wrong splits | wrong payment owners | payments without owner | complete members | complete payments | planted cases asked | question cards | single decisions |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 header matching, first option | 199/201 | 0/201 | 0/201 | 2/201 | 0/32 | 0/32 | 1/12 | 0/12 | 30/32 | 11/12 | 6/6 | 6 | 6 |
| 2 one prompt with all rows | 190/201 | n/a | 2/201 | 9/199 | 0/32 | 0/32 | 0/12 | 2/12 | 22/32 | 10/12 | n/a | n/a | n/a |
| 3 this tool, first option | 199/201 | 0/201 | 0/201 | 2/201 | 0/32 | 0/32 | 1/12 | 0/12 | 30/32 | 11/12 | 6/6 | 6 | 6 |
| 4 this tool, before answers | 132/201 (no question needed 132/201) | 20/201 | 49/201 | 0/132 | 0/23 | 0/32 | 0/2 | 0/2 | 23/32 | 2/12 | 6/6 | 6 | 6 |
| 5 this tool, after true answers | 201/201 | 0/201 | 0/201 | 0/201 | 0/32 | 0/32 | 0/12 | 0/12 | 32/32 | 12/12 | 6/6 | 6 | 6 |

"No question needed" is counted from the answer key alone: the fields that stand undamaged and need no answer about who somebody is. It does not check that this program can read them (it refuses a phone with a foreign prefix, for one) and does not count rows that wait because a column header is unknown, so it is not a share this program could reach.
<!-- /results -->
