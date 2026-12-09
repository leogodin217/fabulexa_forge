# security-logs / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_account | 117 | 8 | 117 |
| dim_date | 120 | 13 | 120 |
| dim_firewall_rule | 9 | 6 | 9 |
| dim_fleet_host | 104 | 5 | 104 |
| dim_host | 121 | 7 | 121 |
| dim_server | 48 | 10 | 42 |
| fact_host_approach_anytime | 437 | 5 | 121 |
| fact_host_approach_burst | 3411 | 5 | 121 |
| fact_host_approach_business_hours | 153 | 5 | 121 |
| fact_host_dispatch | 242 | 5 | 121 |
| fact_host_session_developer | 332260 | 5 | 121 |
| fact_host_session_finance | 174181 | 5 | 121 |
| fact_host_session_kiosk | 75372 | 5 | 121 |
| fact_host_session_service_account | 128135 | 5 | 121 |
| fact_host_weekend_developer | 17281 | 5 | 121 |
| fact_host_weekend_finance | 13337 | 5 | 121 |
| fact_host_weekend_kiosk | 13354 | 5 | 121 |
| fact_security_event | 438499 | 11 | 438499 |

## Signatures

- dim_server.valid_to: 87.5 % NULL
- dim_server.valid_to_date_key: 87.5 % NULL
- dim_server: 48 rows over 42 distinct server_id
- fact_host_approach_anytime: 437 rows over 121 distinct host_id
- fact_host_approach_burst: 3411 rows over 121 distinct host_id
- fact_host_approach_business_hours.state: 79.1 % NULL
- fact_host_approach_business_hours.left_at: 79.1 % NULL
- fact_host_approach_business_hours: 153 rows over 121 distinct host_id
- fact_host_dispatch.left_at: 50.0 % NULL
- fact_host_dispatch: 242 rows over 121 distinct host_id
- fact_host_session_developer: 332260 rows over 121 distinct host_id
- fact_host_session_finance: 174181 rows over 121 distinct host_id
- fact_host_session_kiosk: 75372 rows over 121 distinct host_id
- fact_host_session_service_account: 128135 rows over 121 distinct host_id
- fact_host_weekend_developer: 17281 rows over 121 distinct host_id
- fact_host_weekend_finance: 13337 rows over 121 distinct host_id
- fact_host_weekend_kiosk: 13354 rows over 121 distinct host_id
- fact_security_event.dst_server_id: 74.6 % NULL
- fact_security_event.rule_id: 76.5 % NULL
- fact_security_event.account_id: 74.7 % NULL

## Columns over 30 % NULL

### dim_server

- valid_to (TIMESTAMP): 87.5 %
- valid_to_date_key (INTEGER): 87.5 %

### fact_host_approach_business_hours

- state (VARCHAR): 79.1 %
- left_at (TIMESTAMP): 79.1 %

### fact_host_dispatch

- left_at (TIMESTAMP): 50.0 %

### fact_security_event

- dst_server_id (BIGINT): 74.6 %
- rule_id (BIGINT): 76.5 %
- account_id (BIGINT): 74.7 %
