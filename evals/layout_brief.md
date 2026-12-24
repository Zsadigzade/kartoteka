Write a layout for a made-up club, with headers as real offices write them.
A layout says how the club's files look, never who is in them. Answer with the JSON object only.

The files, one per role:
- office: the member list, a workbook (.xlsx).
- section: one section's list, a text file (.csv).
- coach: the coach's workbook (.xlsx). The tool that fills it makes one sheet per team.
- payments: the payment list, a workbook (.xlsx).
- form: the registration forms (.pdf), one page per person.

What a column or a form label holds (`holds`):
first_name, last_name, full_name, birth_date, email, phone, guardian_name, guardian_phone, team,
paid_on (payment date), amount, row_number, note (free text of the club).

Styles:
- name_style, for full_name columns: "Jan Novák", "NOVÁK Jan", "Nováková, Jana".
- date_style: "excel" (real dates), "excel and text", "d.m.yyyy", "dd/mm/yyyy", "mm/dd/yyyy".
- money_style: "1 200,00", "1200", "1 200 Kč".
- encoding: "utf-8-sig" or "cp1250". delimiter: ";", ",", "tab". Both matter for the CSV only.
- label_position of the form: "same line" or "line above".

Parts of a file:
- title_rows: lines above the header, may be empty.
- header of a column: one text per header row, top to bottom. All columns of a file have the same number of
  header rows. In an upper header row, repeat one text over neighbouring columns to make one wide title.
  Every column after such a title needs its own title or repeats it.
- hidden_sheet: the name of an old hidden sheet, or null. total_label: the word of a total line, or null.

Rules:
- A name is one full_name column, or a first_name and a last_name column. Every file and the form need a name.
- office needs birth_date, email, phone, guardian_name. section needs birth_date, phone, team.
  payments needs paid_on, amount. The form needs birth_date and phone.
- Slash dates appear only in the section file. In a clean club the section has no slash dates; in any other
  club it has them. The CSV cannot hold "excel" dates.
- File names are plain names with the right ending. Team names can name a spreadsheet sheet.
- counts: office = members in the office list, section = people in the section list (at least 10),
  both = section people who are also in the office list, coach = the coach's entries,
  payments = payment rows, forms = form pages.

Use the line for your club, with exactly these counts, this seed and this value of clean:

1. Clean and tidy, Czech. clean true, seed 101, counts: office 28, section 13, both 5, coach 11, payments 14, forms 4.
2. German headers. clean false, seed 202, counts: office 34, section 15, both 7, coach 13, payments 18, forms 6.
3. Badly shortened Czech headers. clean false, seed 303, counts: office 26, section 11, both 3, coach 9, payments 11, forms 3.
