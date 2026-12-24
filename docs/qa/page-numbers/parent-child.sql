-- What parent-child's page says, each sentence with the query that says it.
-- Read by tools/qa/page_numbers.py, whose docstring gives the form.

-- @ README-overview.md
-- > There are {} groups and {} people: {} in a group and {} in none.
SELECT
  (SELECT count(*) FROM base.groups),
  (SELECT count(*) FROM base.members),
  (SELECT count(group_id) FROM base.members),
  (SELECT count(*) - count(group_id) FROM base.members);

-- @ README-overview.md
-- > There are {} groups with nobody in them, and a plain join will not show you those.
SELECT count(*) FROM base.groups ANTI JOIN base.members USING (group_id);

-- @ README-overview.md
-- > Everything happens in {the first hour and a half of 5 January 2026}. {Some groups are
--   there from the start and others are founded later}.
SELECT
  min(born) = TIMESTAMP '2026-01-05' AND max(born) < TIMESTAMP '2026-01-05 01:30',
  count(*) FILTER (WHERE who = 'group' AND born = TIMESTAMP '2026-01-05') > 0
    AND count(*) FILTER (WHERE who = 'group' AND born > TIMESTAMP '2026-01-05') > 0
FROM (
  SELECT 'group' AS who, created_sim_time AS born FROM base.groups
  UNION ALL SELECT 'member', created_sim_time FROM base.members
);

-- @ README-overview.md
-- > {People arrive one after another}. {Most of them} join one group as they arrive and
--   {stay in it}; {a few never join any}.
-- The group is constant after creation, so it has no history of its own; the group's domain,
-- copied from it, was written once for every member.
SELECT
  count(DISTINCT created_sim_time) = count(*),
  count(group_id) > count(*) / 2,
  (SELECT max(n) = 1 FROM (
    SELECT count(*) AS n FROM bundle.history
    WHERE kind = 'member' AND property = 'group_domain' GROUP BY record_id
  )),
  count(*) FILTER (WHERE group_id IS NULL) BETWEEN 1 AND 6
FROM base.members;

-- @ README-overview.md
-- > The result has fewer rows than `members`
SELECT (SELECT count(*) FROM base.members JOIN base.groups USING (group_id))
  < (SELECT count(*) FROM base.members);

-- @ base.yaml
-- > {} exist from the start and the rest are founded mid-run.
SELECT count(*) FILTER (WHERE created_sim_time = TIMESTAMP '2026-01-05') FROM base.groups;

-- @ base.yaml
-- > or, for {the rare solo arrivals}, joins none.
SELECT count(*) FILTER (WHERE group_id IS NULL) < 0.2 * count(*) FROM base.members;

-- @ README-overview.md
-- no query: "two tables" are the ones the sentence joins
-- > practising joins between two tables.
