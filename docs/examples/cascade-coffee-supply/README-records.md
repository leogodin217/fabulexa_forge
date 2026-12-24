## overview

Cascade Coffee Supply's things, one flat table for each kind, as they stand at the
end of 2026: the file to check an answer against. The tables, columns and ids are
those of the app database, with the columns added that its users have no use for:
how far each thing is in everything it goes through, how often that has begun, what
people have in hand, where things are.

Customers, staff, orders, bills and cases have the number people know them by for
their `id`, `C-1001` for a customer and `SO-218301` for an order; everything else has
a running number.

Some lengths of time are in nanoseconds here, in a column ending in `_ns`, where the app
database has whole `_days` or `_hours`: a day is 86,400,000,000,000 and an hour
3,600,000,000,000.
`order_lines.back_ordered` is the word yes or no here, where the app database has true or
false.

There is no history here. For how a thing came to stand as it does, read the
warehouse or the app database's log. And three columns are empty because
something is over, not because a value is missing: the representative of a
customer nobody looks after, the reason of a hold that has ended, and the vacancy
a customer is no longer waiting for.
