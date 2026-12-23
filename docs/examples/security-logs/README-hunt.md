## overview

**This is the unlabeled tier: the data you hunt in.** It is what a SIEM's
backing store holds after 90 days on a segmented corporate network: the host,
account, server and firewall-rule inventory, every event the collector
logged, which server, account or rule each event involved, and the
inventory's audit of what changed. After a quiet baseline, someone outside the
network starts working at it. No row here says who, when or how: no column
names a session, an intrusion step or a host's purpose. The signal is
behavioural, and finding it is the exercise. The same events arrive as a
live feed (`stream.yaml`), with the same ids and words.

### What to look for (no spoilers)

Join `security_events` to `event_entities` on `event_id`, and on to the
inventory table `entity_type` names:

- **Sessions are yours to find.** No column says which session an event
  belongs to. Order one host's events by `occurred_at` and cut where the gap
  between two events is long: that is sessionizing, and every question below
  is sharper per session than per event. On all but a few hosts a session
  opens with an `account_presented` event.
- **Reach.** Distinct destination servers per host per day, from the
  `destination_chosen` events' server links. Most hosts are habitual; breadth
  is a signal.
- **Denies.** `firewall_evaluated` events link to the rule that matched; one
  with no rule link hit no rule, and the default-deny posture blocked it.
  The baseline is steady: watch for the lift and where it comes from.
- **Failed authentication.** `auth_rejected` events link to nothing; find the
  `account_presented` event just before them on the same host. Which hosts
  present several accounts? Not every `account_presented` is a sign-in: the
  host logs one before the firewall decides, so nearly every denied
  connection has one too, with no `auth_rejected` or `session_opened` after
  it.
- **Volume.** `security_events.details` is JSON text. On a `session_opened`
  event its `bytes_transferred` key holds the bytes that session transferred
  (`details ->> 'bytes_transferred'`). How much does each host usually
  transfer in a session, and which sessions break that habit?
- **Inventory drift.** The three mail servers move to port 9999 for a
  maintenance window (2026-03-06 to 03-07), and the metrics tier is
  decommissioned on 2026-02-14 (see `servers.deactivated_at`). Neither is the
  intrusion: telling operational noise from attack signal is the exercise.

The labeled tier (the warehouse and the answer key) is built from the same
data and names everything above. It is for scoring a hunt, not for doing one.

## scenario

A SIEM backing store: 90 days of firewall and authentication events from a
segmented corporate network, with the inventory of hosts, accounts, servers
and firewall rules they involve.
