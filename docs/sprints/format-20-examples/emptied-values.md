# What a learner sees of an emptied value

Source text for this sprint's phase 2 (E2), moved here from the `revendor-20` sprint's
notes before that sprint's folder goes. Item C3 uses it too.

In Cascade an account loses its representative for about 59 hours, until the next one takes over. 145 emptyings of `account_owner`, 133 of `awaits_hire`, 340 of `hold_reason`; 12 of 607 accounts end with no owner.
`opportunity.expected_value` and `employee.in_thread` carry the mark and are never emptied: the mark says "may", not "does".

| Export | What stands there |
|---|---|
| source, state table | the cell is empty when the record ends empty |
| source, event log | an update from the old value to null, later one from null to the new value |
| dimensional, type 2 | a version of its own with the column empty, between two owners |
| dimensional, type 1 or a fact's own column | empty when the record ends empty |
| fact key `via: reference` through the column | empty for every fact of a record that ends empty, earlier facts too |
| history fact, `via: value` | a row with an empty key for the gap; `where: {value: {not_in: [null]}}` leaves it out and the neighbours keep their ends |
| base | the reference and its `_key` empty together, at any horizon inside the gap |
| stream, playback | an update event with null |
| CSV of any mode | an empty field: the same as an empty text |

**Traps a page must warn of**, each with the query that is right:

1. **"The latest value" by `arg_max`, `max_by` or `last_value(… IGNORE NULLS)`** gives the owner before the gap. Use `ORDER BY … DESC LIMIT 1`, `arg_max_null`, or the version whose range holds the instant.
2. **An `ASOF` join onto a type-2 table or a history fact, on DuckDB 1.3 with fewer than 64 rows on the left,** gives the old owner inside the gap. Tried on 1.3.2: at an instant in the gap `ASOF` answers the old owner, the range join on
   `valid_from` and `valid_to` answers null. Teach the range join. DuckDB 1.4 is right.
3. **Dropping null rows before a window function** lets the old value run on through the gap.
4. **A fact joined to the owner through the record** loses the owner of old orders once the account ends empty. Read it from the row's own value.
5. **An inner join to the owner drops the unassigned accounts**, so sums by owner fall short of the total. Keep a line "nobody".
6. **On a corrupted extract an empty cell may be planted or real.** With the bundle, a planted one disagrees with its history (C6). In the export alone only the answer key tells.
