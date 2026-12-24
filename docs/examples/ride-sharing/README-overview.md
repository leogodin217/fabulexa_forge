## overview

A small ride-hailing service in one city over one week, from Monday 5 January
2026: the people who ask for rides, the drivers who carry them, and every trip
between them.

Riders ask for trips through the day. A free driver is sent within a minute or
two. When every driver is busy, the trip waits its turn in a single line, first come,
first served. The driver then goes to the rider, and the trip ends when it is
completed, or cancelled because the rider did not show up. Requests pile up in
the morning and evening rush, and that is when trips wait.

There are 10,000 riders, 6 drivers and 5 pickup zones. Most riders take no
trip in the week: 1,406 of them ride, most of them once. The week holds 1,531
trips, of which 1,316 were completed and 212 were cancelled; the rest were
still under way when the data ends. A rider's name is a first name that many
riders share, so tell riders apart by their id.

Start with the hour of the day. Count the trips requested in each hour and set
them against the number of drivers: when can the fleet not keep up? A trip's
own row shows only how it stands at the end, so do not look for the wait there.
If these tables record the waits, each one has a start and an end of its own:
see how long they last, and how they grow as a rush goes on.
