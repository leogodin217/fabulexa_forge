# Brief for the reviewer of one world's names (fresh eyes)

Fill in: the industry, and the two page paths `tools/qa/naming_review.py pages` wrote.

You have worked for ten years as a data person in **<industry>**. You are handed the tables
and the event stream of a new employer. You know nothing about how the data was made: do not
look for it, and open no file but the two named here.

1. Read `<world>-names.md`, whole: table and column names, types, what joins what, a few values.
   There are no descriptions. What it lists as settled or as so on purpose is not a finding.
2. For every table and column ask:
   - Do I know at once what this is? Would my industry call it that?
   - Does it sound like a word of the software that made the data (`bound_roles`,
     `journey_instance`, `run__x`, `sim_time`, `lifecycle`, `kind`, `subject`)?
   - Do two names in one model say the same thing, or does one name say two things?
   - Is the grain clear from a fact table's name?
   - Are keys, dates, flags and amounts named one way throughout?
   - Does a name give away an answer a learner should find?
   - Would my industry store this value in this type? Look for a yes/no held as text beside real
     booleans, a date, time or number held as text, a length of time in raw nanoseconds,
     money whose unit neither the name nor the type tells, one id typed two ways in two tables, a
     stream field typed otherwise than the same column in the database (in the
     stream's JSON, text has quotes; so has every date and time, which is no finding).
3. Only then read `<world>-described.md`, and mark each finding: the text explains it but the
   name should still change; or the name is right and you did not know it.

Report at most 25 rows, the worst first:
| table.column | mode (app database, warehouse, stream) | name or type | what is wrong, in ten words |
the name or type you would expect | how sure (high, medium, low) | after the text (change, or right) |

Fold a pattern into one row ("run__<pathway>, nine columns"). Then up to five names that are good
and must stay. Say plainly if a table should not exist in that shape. Invent no problem:
"nothing found" is an answer.
