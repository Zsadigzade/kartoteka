Write one made-up Czech sports club for testing a data import tool. You will not see the tool.
Work only in this folder, offline, with .venv/Scripts/python (openpyxl, fpdf2, pdfplumber) and DejaVuSans.ttf.

Write and run make.py. It creates five files, as five different people would really send them:
an office member list (.xlsx), one section's list (.csv, UTF-8 or Windows-1250), a coach's workbook (.xlsx, one sheet per team),
a payment list (.xlsx), registration forms (.pdf, real text, one form per page).
Invent the people, relations, headers and layouts yourself: 25 to 60 members, 15 to 40 payments,
birth years 1930-2022, payments in 2026, Czech crowns. Some people stand in several files, some in one.
No real person or club. E-mails end in .example.

It must have: (1) a header that says something else than its column holds; (2) one date column that mixes
day-first and month-first slash dates, so that no single order fits; (3) a header row repeated inside a table;
(4) a parent, named as guardian in one file, who pays for the child. Add other mess that real clubs have.

make.py also writes truth.json, from the variables that fill the files, never by reading them back:
{"people":[{"id":1,"fields":{"first_name":"","last_name":"","birth_date":"","email":"","phone":"","guardian_name":"","guardian_phone":""},"teams":[]}],
 "payments":[{"id":1,"person":1,"paid_on":"","amount":0}],
 "cells":[{"file":"","table":"","at":"","raw":"","field":"","person":1,"payment":null,"ok":true,"label":null}],
 "headers":{"file|table":["3"]},
 "cases":[{"id":"","kind":"","rows":["file|table|row"],"field":null,"right":""}]}

people: only true values that exist; dates 2014-04-03, phones +420777123456, e-mails in lower case.
payments: person is the member it is for, not the payer; amount in hellers.
cells: one entry for every cell with a value of a person or payment, right or wrong; not headers or notes.
  Every payment has its name, date and amount in one row.
  table: the sheet name, "csv", or "page 3".
  at: "C7"; "L12:3" for CSV line 12, column 3; "p3:L7" for page 3, line 7 of pdfplumber's extract_text_lines()
  (pages, lines and columns count from 1);
  "sheet name" when only the sheet's name gives the team, one entry per member.
  raw: the stored text; real Excel dates as 2014-04-03, whole numbers as 1250; on a form line only the value.
  field: member.first_name, member.last_name, member.full_name, member.full_name_reversed (last name first),
  member.birth_date, member.email, member.phone, member.guardian_name, member.guardian_phone, enrolment.team,
  payment.paid_on, payment.amount. In a payment row, person is the member and payment is its id.
  ok: true if the right value stands there undamaged; false for typos, wrong or cut values,
  and for the name of a payer who is not the member. label: the printed label, forms only.
headers: the header rows of each sheet and CSV, without repeated ones.
cases: each decision a careful clerk must ask the club about. id: any short unique text.
  rows: every row the decision touches, never empty; row is "7", "12" or "p3".
  kind and right (always a string): person = the member's id as "3", or "two" for two people; date_order = "DMY" or "MDY", one case per date;
  columns = the field, or "nothing"; rows = "data" or "not_data"; conflict = the right value, with field = its short name.

Check that every raw stands at its address. Finish with the numbers of people, payments and cases, nothing else.
