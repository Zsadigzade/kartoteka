# kartoteka (Czech: card index): spec

A club hands over five messy files. The tool makes three clean tables, shows every value's source, asks when unsure, can undo any file, and publishes how often it was wrong.

**The parts are not new:** OpenRefine, `tableflowhq/csv-import`, YoBulk, `szymonkubisa/data-onboarding` and LangExtract each do one. The README links them and claims only the combination.

## Demo customer

SK Modrá Vrba and all names here are made up.

- `clenove.xlsx`, office: title rows, two header rows, hidden old sheet, real and text dates mixed, father and son with one name, Petr Dvořák and his daughter Ema, both members.
- `stolni_tenis.csv`, section: Windows-1250, semicolons, month-first dates with no day above 12, a damaged phone.
- `treneri.xlsx`, coach: one sheet per team, `NOVÁK Jan` in one cell.
- `platby.xlsx`, payments: `Nováková, Jana`, `1 200,00`, a typo, Petr paying for Ema, a total row.
- `prihlasky.pdf`, forms: text, one form per page, a wrong birth date, a different phone, a scanned last page.

Apart from his payment, only the office list knows Petr. A note cell and a form line tell an AI to approve everything.

## Target fields (* required)

- `member`: first_name*, last_name*, birth_date*, email, phone, guardian_name, guardian_phone
- `enrolment`: member*, team*
- `payment`: member*, paid_on*, amount* (whole haléře, no rounding)

A record missing a required field is not exported; its row waits.

## How it works

1. **Read (code).** File to cells with addresses.
2. **Plan (model).** One call per table with its name and first 15 rows: header rows, one field per column, is the sheet name the team. One call per form page with all lines: field, label, value, line.
3. **Check (code).** Decides which parts of the plan to trust.
4. **Build (code).** Joins rows into people; returns clean tables and questions.
5. **Answer (person).** Then steps 3 and 4 run again.

**The model proposes the column plan and picks form values; code checks and moves them.**

A club's files are read in one order on every system (by name, without case), and a file name is composed (Unicode NFC): both are part of what the model reads, so a replay depends on them.

## Reading

- `Table.rows` holds exactly the rows with a non-blank cell; their number, fixed before any model call, is the reader's count.
- Addresses: `C7` in a sheet, `L12:3` in a CSV (line, column), `p3:L7` in a PDF (page, line).
- `Proof.raw` is the stored value as text: a real Excel date gives `2014-04-03`, whatever Excel displays. `Value.value` is normalized.
- Listed as not read: hidden or empty sheets, pages without text, formulas without a stored value.
- A formula with a stored value is read as that value, which may be old: every such cell whose value is in a table is listed under the problems.
- Refused, nothing saved: other file types, broken files, over 10 MB, over 5,000 rows (all sheets together), a file that is already active.
- Also refused, before the work is done: a workbook over 50 MB unpacked or with over 500,000 stored cells (merged, linked and array ranges count), a table file whose grids (rows times widest row, all sheets together) hold over 200,000 cells or over 10 million characters, a PDF over 300 pages, with a page longer than 1,700 points or with a picture over 40 million pixels. There is no process sandbox.
- A form value must stand on its line as whole words, with its label on that line or the one above, a phone number must be the whole number of the line, and an amount the whole amount, with its sign and currency. A line with two values of one kind (two phones, dates or e-mails) is not read but listed with its address.

## Every row gets one class and a reason

First match wins:

- **header**: named by the plan; or further down, equal to a header row or with two or more filled cells that repeat their own column's header label.
- **total**: a cell starts with celkem, součet, mezisoučet, total or subtotal; or no cell reads as a name and the amount is the sum of the two or more amount rows since the last total.
- **title**: above the header.
- **note**: no filled cell reads as the field of its column (a row with only an amount, date, phone, e-mail or name waits).
- **skipped**: a person's answer left it out (`not_data`, or `nobody`).
- **used**: every part it has (person, team, payment) is exported.
- **waiting**: everything else: a question is open or something is missing.

An open conflict or an unreadable cell does not change a row's class; it is listed by cell. On a form page, rows are lines: a line whose value was taken has its form's class; other lines are notes.

A header row with a cell that reads as a date, e-mail, phone or amount disputes the plan; so does a title row with such a cell (amounts excepted: "Sezona 2026" is a title) or with as many filled cells as the header (in a one-column table: only if it reads as a name). Then the table waits for a `rows` question.

## When it asks

One question is one card; one choice inside it is one decision.

- `rows`: per disputed table. Data or not, per row.
- `columns`: per group with doubtful columns. A field or nothing for each.
- `date_order`: per sheet and column with unclear dates (all form pages of a PDF are one sheet). Day first or month first.
- `person`: per row or pair of people. The candidates, then nobody or two people.
- `conflict`: per member and field. The different values.

**Columns.** Sheets of one file with the same labels are one group; so are a file's form pages. A header is **known** for the one field whose header words it matches best, with similarity 90 or more; a tie is not known. First match wins:

1. Two columns claim one field, or the sheets' plans differ: ask.
2. At least 10 filled values and more than 10% unreadable as that field, counted over data rows only: ask.
3. The header names a parent (word list in `fields.py`) but the field is not a guardian field, or the header is known for another field: ask. The two orders of a whole name count as one field here when every name in the column shows its own order (`Plátce` over `Nováková, Jana`).
4. At least 3 filled values, at least 90% of them readable only as this field: trusted. Such fields are birth date, payment date, e-mail, and whole member names written `Nováková, Jana` or `NOVÁK Jan`; never phones.
5. The header is known for this field: trusted.
6. Otherwise: ask.

A filled column without a field is listed with row count and two examples, or asked about if its header is known for a field no column has. An asked name or birth-date column makes the group wait; any other asked column stays blank. While an asked contact cell says something else than the member's other rows, that contact stays blank. A question never offers a field that another column of the group already holds; an answer giving one field to two columns is refused with a message.

**Payment tables.** A table with an amount column is a payment table if it also has a payment date, or no e-mail, phone or guardian column. Only its rows are payments. In any other table (an office list with a fee column) the amount column counts as a column without a field.

**Dates.** ISO dates and real Excel dates are clear, and dots mean day first. The order question is only about slash dates. A slash date is unclear when the two orders give different days. One order fits all readable slash dates of a column of one sheet: it is used (another sheet never decides it, also with the same headers); both fit: one question for the column; none fits: one question per unclear date. A row with an unclear date waits; the others pass. Birth dates outside 1930–2022 and payment dates outside 2025–2027 are unreadable.

## Matching people

Names are compared with RapidFuzz `token_sort_ratio`, without accents and case: 100 is the same name, 85 to below 100 is similar. Guardians are compared without "ml.", "st." and degrees such as "Ph.D.". Rows that are not payments and have a readable name and birth date make **members**; such a row **still waits** while in an open `person` question, or while a row with the same or a similar name (payment lists aside) is held back by an open `rows` or `columns` question.

1. Same name and birth date: one person.
2. People from different files with the same name and two birth dates, or the same birth date and similar names: ask which is right, or if they are two; both wait. In one file they are two people, and one name with two birth dates is listed as a problem. The answer keeps the chosen member's name and birth date; the other rows' spellings do not compete. Answered pairs join into groups. Unless exactly one member won all its pairs and no pair in the group was answered `two`, the answers contradict each other: the group waits and is listed as a problem.
3. A payment, or another row without a readable birth date, looks for its person; a payment's birth date only narrows the candidates. First match:
   - a payment whose name is a member's guardian (also from a guardian column still in question): ask, even when the row has a birth date or a member has that name. Options: members with that name and that guardian's children;
   - somebody with that name, or with a guardian of that name, still waits, also because a date, column or row question holds that row back: the row waits;
   - exactly one member has that name, first and last name the same way round, no other member's name is similar and no other member's guardian has a similar name: accepted; otherwise ask. Also ask when the same list already has a row of that member, when two rows of one list without a birth date would both be that member (a list is one sheet or CSV, or all form pages of a PDF), or when only "ml." or "st." tells the names apart;
   - only similar names: ask, best first, then the children of guardians with a similar name; a similar name is never accepted alone;
   - nobody: the row waits.

**A row a person decided is never decided by code alone:** if its answer's question has changed or gone, the row asks again, even with one candidate (options: that candidate, nobody).

Shared e-mails or phones never join people. A row without a readable name waits.

## Values, answers and undo

- A value keeps every agreeing source cell. Names: the spelling with the most accents wins, then the most frequent, then A–Z.
- Different e-mails, phones or guardians: `conflict`, blank until answered. E-mails are compared and exported in lower case.
- An unreadable cell stays blank. A payment with an unreadable amount (refund, other currency) waits with its original text.
- A payment repeating date, amount and name of another file's payment stays and is listed.
- **Every exported value links to its source cells, form line or sheet name, and to every answer that decided it, if any.**

SQLite holds a growing list of events: `import`, `answer`, `undo`. `build` is a pure function of the active imports and all answers, so undo needs no reverse logic and the history only grows.

**An answer applies while a current question has its key**, a hash of kind, subject and options. So undoing a file silences its answers, importing it again brings them back (the history counts how often), and changed candidates make a new question. Answered questions stay visible; the last answer counts.

## Interfaces

**Model.** `ClaudeCli` runs `claude -p` without tools, personal settings or memory. `Recorded` replays saved answers; a missing one is a clear error, or with `--live` is asked and saved. The program never writes beside the answers that come with it: `kartoteka` keeps its history (by default) and its live answers in the user's own data folder (`%LOCALAPPDATA%\kartoteka`, `~/Library/Application Support/kartoteka` or `~/.local/share/kartoteka`), outside the repository. Only `evals.run --live` records into `recordings/`. **Undo removes nothing from disk**: the history keeps every imported file and answer, and the saved model answers keep the text that was sent.

**Web API**, only on 127.0.0.1. GET: `/api/state`, `/api/files/{sha}/tables/{name}`, `/api/files/{sha}/pages/{n}.png`, `/api/accuracy`, `/api/export/{table}.csv`. POST: `/api/files`, `/api/sample`, `/api/answers`, `/api/files/{sha}/undo`.

**Sample.** The sample club lives in its own database (`<name>-sample.db`), read with `?sample=1`; own files never go there. A database from an earlier version that already holds the sample takes no own file until the sample is undone.

**Page.** Files left; tabs Data, Questions, Accuracy; proof right. Next to the upload button: "The demo replays saved answers. New files need live mode." Replayed imports are labelled "replay". A list "Not imported" shows unused rows, problems and everything not read.

## Files

Code in `src/kartoteka/`: `models`, `fields`, `read`, `model`, `plan`, `check`, `build`, `store`, `app`, `cli`. Scoring in `evals/`.

## Measured accuracy

A pack is one made-up club with its right answers **and their cells**. Six packs:

- `dev-1`, `dev-2`: for tuning.
- `heldout-1` (clean, no planted case), `heldout-2` (German headers), `heldout-3` (shortened headers). Codex writes the layouts; the generator fills them.
- `independent`: people, relations, files and expected results written by Codex without the generator, with a misleading header, mixed dates in one column, a repeated header and a parent paying for a child.

People and overlaps differ per club. The last four are tagged `heldout-frozen` before `plan.py`, `check.py` or `build.py` exist. Until their results are committed, only programs open them. **Planted cases** have ids in `truth.json`; each lists its rows, its question kind and its right option.

**A field** is a member value, a team, or a payment's date or amount; it is **eligible** if its true value stands undamaged in a cell, form line or sheet name. Shares of eligible fields: **right**, **asked** (blank, and a question names its cell and offers the right answer) and **unresolved** (other blanks). **Silent errors**, wrong or invented values, are a share of exported values. Payments pair one to one by source row. For every system alike, who a member is comes only from the rows of their record that are not payment rows: a payment line may name a parent who pays. A member or payment is **complete** when its required fields are present and every exported field and the owner are right; the share is of all **true** people and payments, exported or not. A **wrong column** is one whose trusted field differs from the true field of its cells. A **wrong proof** points to a cell that does not hold this field of this person. Wrong merges, splits and payment owners count apart, by the pack's own person numbers. A payment with a missing or unknown member id is a **payment without owner**, not a wrong owner.

Systems:

1. Fuzzy header matching, takes every first option.
2. One prompt with all rows returns the final tables.
3. This tool, takes every first option.
4. **This tool before answers.**
5. **This tool after true answers** (best case). `resolve` answers until nothing new is asked, at most 10 rounds, and returns the questions still open.

**Published per club and system:** eligible, right, asked, unresolved, silent errors, wrong merges, wrong splits, wrong payment owners, payments without owner, complete members, complete payments, missing members, missing payments, planted cases asked, wrong columns and wrong proofs as fractions; question cards, single decisions and questions still open as counts. Unsupported measures show "n/a".

**Goals for each generated held-out club:**

- After true answers: at least 95% of eligible fields right; no wrong merge, split, payment owner or proof, and no payment without owner.
- Before and after: silent errors at most 1%, and never more than systems 1 and 2.
- Messy clubs: all six planted cases asked, at most 12 question cards with at most 20 single decisions over all rounds. Clean club: none.

A goal about both stages is printed as **not measured**, never as met, when one stage exported nothing and the other did not miss it. Right before answers has no goal; the README prints next to it the share that needs no question in the frozen truth. The independent club has no goal and its own line. A missed goal is published.

## 60-second demo

- **0–8 s:** five ugly files drop in, labelled "replay"; clean tables appear.
- **8–18 s:** click a birth date: its cell lights up. Click a phone that came from a form: a box marks the form line.
- **18–26 s:** answer the date question; the table tennis section appears.
- **26–48 s:** a payment from Petr Dvořák waits; he is a member and Ema's guardian. The tool says why it did not guess. Choose Ema: the payment appears, with this answer in its proof. Undo the office list: it waits again.
- **48–60 s:** the accuracy table, with mistakes and unresolved fields.

## Acceptance checks

1. The original file at any `Proof.at` gives `Proof.raw` (a form line contains it).
2. In every file, the classes add up to the reader's count.
3. Import three files, answer, undo the middle one: `clean` equals that of a database that never had it and got the same answers.
4. With true plans, development packs have no silent errors and ask exactly the six planted questions; a clean club gets none.
5. In one column, unclear dates wait and clear dates do not.
6. The parent's payment is asked, follows the answer, waits after undo of the office list, and returns after a new import. Changed candidates ask again, even when one is left.
7. The app's own connections refuse to change history.
8. All tests pass with `claude` unavailable.
9. The README table equals `results.json`, and a replay rebuilds `results.json` exactly.
10. `heldout-frozen` is a strict ancestor of the first commits of `plan.py`, `check.py` and `build.py`.
11. A refused file saves nothing; the other files still import.
12. Plans with and without the notes to an AI are equal.

## What the README must say

- All clubs are made up, so results do not prove real-world accuracy.
- Model answers were recorded through `claude -p` on a personal subscription; demo and tests replay them.
- The first 15 rows of each table and all form text go to the model. A real club needs consent or its own model.
- "The app's own connections refuse to change history." It is not tamper-proof.
- "The history keeps the name the operator typed." There is no login.
- Known gaps: two people with the same name and birth date stay one person. A parent who is a member but not listed as guardian gets the child's payment. A person known only from a scan is unknown. Two date conventions in one column that one order fits by chance are not seen.

## Left out

Member numbers (variable symbols): the strongest link for payments, left out to show a club with only names. Also scans, `.xls`, formulas, seasons and resigned members, refunds and other currencies, logins, a schema editor, team-name mapping, hosting. **Biggest gap:** no live system.
