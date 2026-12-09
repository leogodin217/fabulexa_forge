# security-logs / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| accounts | 117 | 12 | 117 |
| engine__pairing | 0 | 13 | 0 |
| firewall_rules | 9 | 11 | 9 |
| hosts | 121 | 42 | 121 |
| security_events | 438499 | 12 | 438499 |
| servers | 42 | 11 | 42 |

## Signatures

- accounts.deactivated_at: 100 % NULL
- engine__pairing: 0 rows
- firewall_rules.deactivated_at: 100 % NULL
- firewall_rules.origin_number: 100 % NULL
- hosts.deactivated_at: 100 % NULL
- hosts.session_developer_state: 63.6 % NULL
- hosts.session_finance_state: 71.1 % NULL
- hosts.session_kiosk_state: 71.1 % NULL
- hosts.weekend_developer_state: 63.6 % NULL
- hosts.weekend_finance_state: 71.1 % NULL
- hosts.weekend_kiosk_state: 71.1 % NULL
- hosts.session_service_account_state: 97.5 % NULL
- hosts.approach_anytime_state: 98.3 % NULL
- hosts.approach_burst_state: 99.2 % NULL
- hosts.approach_business_hours_state: 99.2 % NULL
- security_events.deactivated_at: 100 % NULL
- servers.deactivated_at: 92.9 % NULL
- servers.origin_number: 100 % NULL

## Columns over 30 % NULL

### accounts

- deactivated_at (TIMESTAMP): 100.0 %

### firewall_rules

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %

### hosts

- deactivated_at (TIMESTAMP): 100.0 %
- session_developer_state (VARCHAR): 63.6 %
- session_finance_state (VARCHAR): 71.1 %
- session_kiosk_state (VARCHAR): 71.1 %
- weekend_developer_state (VARCHAR): 63.6 %
- weekend_finance_state (VARCHAR): 71.1 %
- weekend_kiosk_state (VARCHAR): 71.1 %
- session_service_account_state (VARCHAR): 97.5 %
- approach_anytime_state (VARCHAR): 98.3 %
- approach_burst_state (VARCHAR): 99.2 %
- approach_business_hours_state (VARCHAR): 99.2 %

### security_events

- deactivated_at (TIMESTAMP): 100.0 %

### servers

- deactivated_at (TIMESTAMP): 92.9 %
- origin_number (BIGINT): 100.0 %
