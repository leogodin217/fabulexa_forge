# security-logs / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| accounts | 117 | 11 | 117 |
| event_entities | 325939 | 4 | 325936 |
| firewall_rules | 9 | 10 | 9 |
| fleet_hosts | 104 | 10 | 104 |
| managed_hosts | 17 | 9 | 17 |
| security_events | 438502 | 5 | 438499 |
| servers | 42 | 10 | 42 |
| versions | 172 | 6 | 172 |

## Signatures

- accounts.deactivated_at: 100 % NULL
- event_entities: 325939 rows over 325936 distinct event_id
- firewall_rules.deactivated_at: 100 % NULL
- fleet_hosts.deactivated_at: 100 % NULL
- managed_hosts.deactivated_at: 100 % NULL
- security_events: 438502 rows over 438499 distinct id
- servers.deactivated_at: 92.9 % NULL

## Columns over 30 % NULL

### accounts

- deactivated_at (TIMESTAMP): 100.0 %

### firewall_rules

- deactivated_at (TIMESTAMP): 100.0 %

### fleet_hosts

- deactivated_at (TIMESTAMP): 100.0 %

### managed_hosts

- deactivated_at (TIMESTAMP): 100.0 %

### servers

- deactivated_at (TIMESTAMP): 92.9 %
