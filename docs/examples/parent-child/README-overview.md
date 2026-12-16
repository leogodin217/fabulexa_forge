## overview

A small set of groups and the people who belong to them, made for practising
joins between two tables.

Everything happens in the first hour and a half of 5 January 2026. Some groups
are there from the start and others are founded later. People arrive one after
another. Most of them join one group as they arrive and stay in it; a few
never join any.

There are 12 groups and 27 people: 23 in a group and 4 in none.

Start by joining `members` to `groups` on `group_id`. The result has fewer
rows than `members`: who is missing, and why? Then turn it round and list
every group with its number of people. There are 2 groups with nobody in them,
and a plain join will not show you those.
