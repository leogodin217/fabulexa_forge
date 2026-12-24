## overview

**This is the labeled tier. It gives the answer away.** A segmented corporate
network over 90 days from 2026-01-05: after a 34-day clean
baseline, four external hosts begin approaching it, probing routes and
presenting credentials for accounts they do not own. This export names all of
it: which hosts are the attackers (`host_role` is `'external'` on the four),
which events belong to their intrusion (the session type is `approach_*` on
their 2,687 events), and each intrusion walk state by state. The warehouse
keeps the sessions and the intrusion journeys by name; the answer key (the
base export) hides nothing and adds every generator internal.

Use it to score a hunt, to label a detector's training set, or to explain a
finding after the fact. **Never hand it to students as their hunting data:**
one query against it ends the exercise. Students hunt in the unlabeled tier,
the source database (`source.yaml`) and the live feed (`stream.yaml`), where
no row and no event names the attack.

When scoring a hunt, know that transfer volume alone does not find the
intrusion. The six sessions it opens lie inside normal traffic: they transfer
between 248,760 and 3,244,776 bytes, and 5,304 of the 98,284 ordinary sessions
transfer more than the largest of them.
