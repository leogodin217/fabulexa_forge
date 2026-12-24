-- What security-logs' pages say, each sentence with the query that says it.
-- Read by tools/qa/page_numbers.py, whose docstring gives the form.

-- Events in the order the host logged them, with the session each belongs to.
CREATE VIEW logged AS
SELECT *,
  session_type LIKE 'approach%' AS intrusion,
  row_number() OVER (
    PARTITION BY src_host_id, session_type, session_number ORDER BY occurred_at, event_id
  ) AS place_in_session
FROM dimensional.fact_security_event;

CREATE VIEW decisions AS
SELECT e.*, r.action,
  e.rule_id IS NULL OR r.action = 'deny' AS denied,
  EXISTS (
    FROM dimensional.fact_security_event a
    WHERE a.event_type = 'account_presented' AND a.src_host_id = e.src_host_id
      AND a.session_type = e.session_type AND a.session_number = e.session_number
      AND a.occurred_at <= e.occurred_at
  ) AS has_account
FROM logged e LEFT JOIN dimensional.dim_firewall_rule r USING (rule_id)
WHERE e.event_type = 'firewall_decision';

-- @ README.md
-- > a {}-day SIEM corpus with an unlabeled intrusion
SELECT date_diff('day', min(occurred_at), max(occurred_at) + INTERVAL 1 SECOND)
FROM source.security_events;

-- @ README.md
-- > simulated for {} days from {}: {} internal hosts (developers, finance, kiosks, service
--   accounts) run role-specific sessions against a {}-server service estate behind a {}-rule
--   firewall.
SELECT
  (SELECT date_diff('day', min(occurred_at), max(occurred_at) + INTERVAL 1 SECOND)
    FROM source.security_events),
  (SELECT min(occurred_at)::DATE FROM source.security_events),
  (SELECT count(*) FROM dimensional.dim_host
    WHERE host_role IN ('developer', 'finance', 'kiosk', 'service_account')),
  (SELECT count(*) FROM source.servers),
  (SELECT count(*) FROM source.firewall_rules);

-- @ README-evaluate.md
-- > A segmented corporate network over {} days from {}
SELECT date_diff('day', min(occurred_at), max(occurred_at) + INTERVAL 1 SECOND),
  min(occurred_at)::DATE
FROM source.security_events;

-- "Inside normal traffic": every ordinary host has a session larger than the intrusion's largest.
-- @ README-evaluate.md
-- > The {} sessions it opens {lie inside normal traffic}: they transfer between {} and {} bytes, and
--   {} of the {} ordinary sessions transfer more than the largest of them.
WITH opened AS (
  SELECT src_host_id, intrusion, (details ->> 'bytes_transferred')::DOUBLE AS bytes
  FROM logged WHERE event_type = 'session_established'
), attack AS (
  SELECT count(*) AS sessions, min(bytes) AS least, max(bytes) AS most FROM opened WHERE intrusion
)
SELECT any_value(sessions),
  min(bytes) < any_value(least) AND (SELECT min(largest) FROM (
    SELECT max(bytes) AS largest FROM opened WHERE NOT intrusion GROUP BY src_host_id
  )) > any_value(most),
  any_value(least), any_value(most), count(*) FILTER (WHERE bytes > most), count(*)
FROM opened, attack WHERE NOT intrusion;

-- @ README-hunt.md
-- > It is what a SIEM's backing store holds after {} days on a segmented corporate network
SELECT date_diff('day', min(occurred_at), max(occurred_at) + INTERVAL 1 SECOND)
FROM source.security_events;

-- @ README-hunt.md
-- > A SIEM backing store: {} days of firewall and authentication events
SELECT date_diff('day', min(occurred_at), max(occurred_at) + INTERVAL 1 SECOND)
FROM source.security_events;

-- The first event of an external host, in whole days after the log opens.
-- @ README.md, README-evaluate.md
-- > {}-day clean baseline, {} external hosts begin approaching
SELECT date_diff('day', (SELECT min(occurred_at) FROM logged), min(occurred_at)),
  count(DISTINCT src_host_id)
FROM logged WHERE intrusion;

-- @ README.md
-- > `dim_host.host_role` is `'external'` on the {} attackers, `fact_security_event.session_type`
--   is `approach_*` on their {} events, and the {} `fact_host_approach_*` tables
SELECT
  (SELECT count(*) FROM dimensional.dim_host WHERE host_role = 'external'),
  (SELECT count(*) FROM logged WHERE intrusion),
  (SELECT count(*) FROM duckdb_tables()
    WHERE database_name = 'dimensional' AND table_name LIKE 'fact_host_approach_%');

-- @ README-evaluate.md
-- > (`host_role` is `'external'` on the {}), which events belong to their intrusion (the
--   session type is `approach_*` on their {} events)
SELECT
  (SELECT count(*) FROM dimensional.dim_host WHERE host_role = 'external'),
  (SELECT count(*) FROM logged WHERE intrusion);

-- @ README.md
-- > `security_events` ({} immutable rows
SELECT count(*) FROM source.security_events;

-- @ README.md
-- > `versions` (the inventory's change audit: {one create per host and server, the mail tier's
--   port moves and the metrics decommissioning})
SELECT count(*) FILTER (WHERE event = 'create') = 121 + 42
  AND count(DISTINCT (item_type, item_id)) FILTER (WHERE event = 'create') = 121 + 42
  AND count(*) FILTER (WHERE event = 'update' AND json_exists(changes, '$.port')) = 6
  AND count(*) FILTER (WHERE event = 'update' AND json_exists(changes, '$.active')) = 3
  AND count(*) = 121 + 42 + 6 + 3
FROM source.versions;

-- @ README.md
-- > `server_inventory` ({} CDC events: seed, {two port moves of the mail tier}, {}
--   decommissioned metrics servers)
SELECT count(*),
  count(DISTINCT ts) FILTER (WHERE (op ->> '$') = 'u') = 2
    AND count(*) FILTER (WHERE (op ->> '$') = 'u' AND (after ->> 'service') = 'mail') = 6,
  count(*) FILTER (WHERE (op ->> '$') = 'd')
FROM stream.server_inventory;

-- @ README.md
-- > one journey fact per session or approach lifecycle (`fact_host_<lifecycle>`, {} tables)
SELECT count(*) FROM duckdb_tables()
WHERE database_name = 'dimensional' AND table_name LIKE 'fact_host_%';

-- @ README.md
-- > and `engine__pairing` ({empty, under its contract name: the world declares no match})
SELECT count(*) = 0 FROM base.engine__pairing;

-- @ README.md
-- > the emit's own anchor ({2026-01-05T08:00:00} UTC)
SELECT min(created_at) = TIMESTAMP '2026-01-05 08:00:00' FROM source.servers;

-- @ README.md, README-hunt.md
-- > {Most hosts are habitual}
SELECT count(*) FILTER (WHERE breadth = 'focused') > 0.5 * count(*) FROM base.hosts;

-- @ README.md, README-hunt.md
-- > `firewall_evaluated` events link to the rule that matched; one with no rule link hit no
--   rule, and the default-deny posture blocked it.
-- No session is opened by a connection that hit no rule: the next event on the same session is
-- never a sign-in.
SELECT count(*) = 0
FROM decisions d JOIN logged n
  ON n.src_host_id = d.src_host_id AND n.session_type = d.session_type
  AND n.session_number = d.session_number AND n.place_in_session = d.place_in_session + 1
WHERE d.rule_id IS NULL AND n.event_type IN ('session_established', 'auth_failure');

-- @ README.md, README-hunt.md
-- > {The baseline is steady}: {watch for the lift and where it comes from}.
-- The share of connections denied: week by week before the first intrusion event within one
-- point, then at its highest in a week the external hosts are denied in.
WITH weeks AS (
  SELECT date_trunc('week', occurred_at) AS week,
    100.0 * count(*) FILTER (WHERE denied) / count(*) AS pct,
    100.0 * count(*) FILTER (WHERE denied AND intrusion) / count(*) AS external_pct,
    max(occurred_at) < (SELECT min(occurred_at) FROM logged WHERE intrusion) AS before
  FROM decisions GROUP BY 1
)
SELECT max(pct) FILTER (WHERE before) - min(pct) FILTER (WHERE before) < 1,
  max(pct) > 3 + max(pct) FILTER (WHERE before) AND arg_max(external_pct, pct) > 3
FROM weeks;

-- @ README.md, README-hunt.md
-- > {`auth_rejected` events link to nothing}; find the {`account_presented` event just before
--   them} on the same host. {Which hosts present several accounts}?
SELECT
  (SELECT count(*) = 0 FROM source.security_events e JOIN source.event_entities x
    ON x.event_id = e.id WHERE e.event_type = 'auth_rejected'),
  (SELECT count(*) FILTER (WHERE belongs) > 0.99 * count(*) FROM (
    SELECT event_type, session_type || session_number = last_value(
        CASE WHEN event_type = 'account_presented' THEN session_type || session_number END
        IGNORE NULLS) OVER (PARTITION BY src_host_id ORDER BY occurred_at, event_id) AS belongs
    FROM logged) WHERE event_type = 'auth_failure'),
  (SELECT count(*) = 4 AND bool_and(host_role = 'external') FROM (
    SELECT src_host_id FROM logged GROUP BY 1 HAVING count(DISTINCT account_id) > 1)
    JOIN dimensional.dim_host ON host_id = src_host_id);

-- @ README.md, README-hunt.md
-- > {Not every `account_presented` is a sign-in}: the host logs one before the firewall decides,
--   so {a denied connection can have one too}, with no `auth_rejected` or
--   `session_opened` after it.
SELECT
  (SELECT count(*) FILTER (WHERE event_type = 'account_presented')
    > count(*) FILTER (WHERE event_type IN ('auth_failure', 'session_established')) FROM logged),
  (SELECT count(*) FILTER (WHERE has_account) > 0 FROM decisions WHERE denied);

-- @ README.md, README-hunt.md
-- > On a `session_opened` event its `bytes_transferred` key holds the bytes that session
--   transferred
SELECT bool_and((details ->> 'bytes_transferred')::DOUBLE > 0)
FROM source.security_events WHERE event_type = 'session_opened';

-- @ README.md, README-hunt.md
-- > The {} mail servers move to port {} for
SELECT count(DISTINCT server_id), min(port)
FROM dimensional.dim_server
WHERE service = 'mail' AND valid_from <> TIMESTAMP '2026-01-05 08:00' AND valid_to IS NOT NULL;

-- @ README.md, README-hunt.md
-- > maintenance window ({} to {03-07})
SELECT min(valid_from)::DATE, max(valid_to)::DATE = DATE '2026-03-07'
FROM dimensional.dim_server
WHERE service = 'mail' AND port = 9999;

-- @ README.md, README-hunt.md
-- > the metrics tier is decommissioned on {}
SELECT min(deactivated_at)::DATE FROM source.servers WHERE hostname LIKE 'metrics%'
HAVING count(deactivated_at) = count(*) AND count(DISTINCT deactivated_at) = 1;

-- @ dimensional.yaml
-- > {Populated on every account}.
SELECT count(owner_host_id) = count(*) FROM dimensional.dim_account;

-- @ dimensional.yaml
-- > {NULL when the owner is a managed host, not one of the fleet}.
SELECT bool_and((a.owner_fleet_host_id IS NULL) = (m.id IS NOT NULL))
FROM dimensional.dim_account a LEFT JOIN source.managed_hosts m ON m.id = a.owner_host_id;

-- @ dimensional.yaml
-- > The event's number, from {}; {the same number as security_events.id in the source database
--   and event_id in the live feed}.
SELECT min(event_id),
  (SELECT count(*) FROM dimensional.fact_security_event f
    JOIN source.security_events s ON s.id = f.event_id AND s.occurred_at = f.occurred_at
      AND s.src_host_id = f.src_host_id
    JOIN stream.security_events m ON (m.key ->> 'event_id')::BIGINT = s.id
      AND (m.after ->> 'src_host_id')::BIGINT = s.src_host_id) = count(*)
FROM dimensional.fact_security_event;

-- @ dimensional.yaml
-- > Event category; {one of connection_attempt, firewall_decision, account_presented,
--   auth_failure, session_established}. account_presented is the account the host picked for the
--   session, logged before the firewall decision, {so nearly every denied connection has one
--   too}
SELECT
  (SELECT count(DISTINCT event_type) = 5 AND bool_and(event_type IN ('connection_attempt',
    'firewall_decision', 'account_presented', 'auth_failure', 'session_established'))
    FROM logged),
  (SELECT count(*) FILTER (WHERE has_account) > 0.95 * count(*) FROM decisions WHERE denied);

-- @ dimensional.yaml
-- > {Populated only on connection_attempt events}.
SELECT bool_and((dst_server_id IS NOT NULL) = (event_type = 'connection_attempt')) FROM logged;

-- @ dimensional.yaml
-- > {Populated only on firewall_decision events}; NULL there means no rule matched
SELECT bool_and(event_type = 'firewall_decision') FROM logged WHERE rule_id IS NOT NULL;

-- @ dimensional.yaml
-- > {Populated only on account_presented events}, {denied connections' included}.
SELECT bool_and((account_id IS NOT NULL) = (event_type = 'account_presented')),
  (SELECT bool_or(has_account) FROM decisions WHERE denied)
FROM logged;

-- @ base.yaml
-- > The kind of record that originated the event; {always 'host'}.
SELECT bool_and(subject_kind = 'host') FROM base.security_events;

-- @ base.yaml
-- > or one of the {} external approach hosts.
SELECT count(*) FROM base.hosts WHERE host_role = 'external';

-- @ base.yaml
-- > 'external' marks the {} intrusion hosts.
SELECT count(*) FROM base.hosts WHERE host_role = 'external';

-- @ base.yaml
-- > {attempt_rejected, staging and moving occur only on the approach_* lifecycles}.
SELECT bool_and(session_type LIKE 'approach%') FROM base.security_events
WHERE (context ->> 'stage') IN ('attempt_rejected', 'staging', 'moving');

-- @ base.yaml
-- > carries stage and bytes_transferred on session_opened events, stage on auth_rejected events,
SELECT
  bool_and(json_keys(context) = CASE event_type
    WHEN 'session_opened' THEN ['stage', 'bytes_transferred']
    WHEN 'auth_rejected' THEN ['stage'] ELSE [] END)
FROM base.security_events;

-- @ source.yaml
-- > Position of this binding among its event's bindings, from {}.
SELECT min(sequence_number) FROM source.event_entities;

-- @ README.md
-- no query: what the repository holds beside the data, checked by reading it
-- > five configs, two lessons
-- > with the two README overlays they name
-- > Lesson 1: hunt
-- > Exit 0 means clean; exit 1 lists every table
-- > names the two configs of this tier
-- > Lesson 2: evaluate
-- > The five configs

-- @ README.md, README-hunt.md
-- no query: any two events, not a count
-- > the gap between two events is long

-- @ dimensional.yaml
-- > the {} machines that are not managed by hand. The {} that are ({} workstations, the service
--   boxes and the external hosts) are in dim_host alone.
SELECT
  (SELECT count(*) FROM dimensional.dim_fleet_host),
  count(*),
  count(*) FILTER (WHERE zone = 'workstation')
FROM dimensional.dim_host
WHERE host_id NOT IN (SELECT fleet_host_id FROM dimensional.dim_fleet_host);

-- @ dimensional.yaml
-- > Which session of that type it is for the host, from {}; {(src_host_id, session_type,
--   session_number) identifies one session}.
-- A host's sessions of one type are numbered without a gap.
SELECT min(session_number),
  (SELECT bool_and(numbers = last_number) FROM (
    SELECT src_host_id, session_type, count(DISTINCT session_number) AS numbers,
      max(session_number) AS last_number
    FROM dimensional.fact_security_event GROUP BY ALL))
FROM dimensional.fact_security_event;
