# Field map of the 23 source documents

This catalogue came from reading the scans and Word files in the Google Drive
folder. It is the reference for deciding what a "field" is in each document.
Forms **03-17** are mapped field by field in `src/formmaps.py` (07 and 11 share one map).
Forms 01 and 02 are reference documents. The Word forms **18-22** and the completed
list **23** are not mapped.

| # | Document (type) | Fields / structure |
| --- | --- | --- |
| 01 | دليل الإجراءات (procedure guide) | Free text: introduction, 4 stages and their steps, records kept at each step, conclusion |
| 02 | رسم بياني (flowchart) | 4 stages, 2 items each |
| 03 | استدعاء (summons) + بطاقة اتصال (contact card) | p1: date, name, address, contact person, day, time, signature. p2: recipient, child's name, birth date, address, fixed request text |
| 04 | ملف حالة اجتماعية (social case file) | File no., opening date, identity, national ID, age group, referral source, problem, at-risk/delinquent classification, both parents, housing and equipment, income and social coverage, family type and relationships, decisions, investigator |
| 05 | المشروع التربوي الافرادي (individual education plan) | Name, birth date, admission date, plan date, year, signature; boxes for initial results, objectives, programme, 6-month duration, final results, recommendations |
| 06 | المشروع التكويني الافرادي (individual training plan, Arabic + French) | Beneficiary, birth date/place, admission, plan date, year, trainer, specialty; initial results, objectives, programme, means available/needed, duration, final evaluation, recommendations |
| 07, 11 | التدخل التربوي (educational file — same template, two scans) | School level, dropout date/reasons, activities, hobbies, expectations, reference educator; grids: behaviour (12), levels (3×5), evaluation card (15 behaviours × 3 rounds), skills and family involvement (17 rows); results, signature |
| 08 | دليل المحادثة الفردية (interview guide) | Identity, parents, siblings, who accompanied the child, referral source, training history, hobbies, free time, guardian, needs met, expected services, motivation, notes, interviewer, date |
| 09 | Activity notebook, 6 forms | Daily programme; 8 entry slips/page; initial evaluation (11 skills × 3 domains × yes/no/sometimes); final evaluation table; gifts register; referral card |
| 10 | بطاقة متابعة تربوية (follow-up card) | Name, birth date, educator; table: date, intervention, notes |
| 12 | مشروع حياة (life project) | Name, age, level, dropout and joining dates, positive/negative behaviours, hobbies, achievements, work skills, career choices, signatures, team opinion |
| 13 | Attendance sheet | Course year, month, names, days 1–31, absence total, educator, activity, signature |
| 14 | Two activity tables | No., date, topic or skill, audience, headcount, place, partners |
| 15 | جدول أوقات (timetable) | Educator, role, hours, Monday–Friday slots, two signatures |
| 16 | جدول ملاحظة (observation grid) | Child, year; 57 criteria in 8 domains; previous level, current level (1–4), examples |
| 17 | جذاذة التقييم النفسي (psychological assessment) | Identity, background, behaviour/cognition checkboxes, social relations, strengths, difficulties, recommendations |
| 18 | الملف النفسي (full psychological file) | Referral, family and member table, health, pregnancy, birth, development, schooling, adolescence, personality, risk behaviours, tests, clinical observations, diagnosis, plan, signature |
| 19 | الوضع النفسي (psychological summary) | File no., course, name, psychologist, history, family events, 4 personality levels, issues, interventions, proposals, signature and stamp |
| 20, 21 | Individual psychological project / programme | Main and secondary issues; table: date, objectives, method or means, duration, difficulties |
| 22 | خطة التعهد وتعديل السلوك (behaviour plan) | Identity, checklists, 10 risk behaviours with presence and priority, ABC analysis, session schedule, monthly indicators, observation log, goal ratings, final decision |
| 23 | قائمة اسمية (completed participant list) | Ref. 2026/341, stamp date 4 Nov 2026, event اطلاق مسابقة الابتكار الاجتماعي, event date 2026/11/10, venue نزل قرطاج طالسو بقمرت, participants أيمن الفرجاوي and نجلاء ذوادي, signature, handwritten note, 2 stamps, footer contacts |

## Scan-specific risks observed in the source files

- All scans are 300 dpi, but 04, 07, 08 and 11 are faint or speckled; parts of 04 are cut off at the edge.
- Some landscape pages are rotated sideways, not consistently in one direction.
- The scans have no text layer; the Word files can be read directly.
- Drive's built-in text extraction misreads titles (e.g. "التكويني الافرادي" → "الكوفي الأترابي").
- Checkboxes, numbered choices, digit boxes and table cells must be detected as marks, not only as text.
- Template quirks: 07 and 11 order their middle pages differently, 14 skips row 5, all three pages of 16 are numbered "2".
- Two centres appear in the forms: Siliana and Bizerte.
