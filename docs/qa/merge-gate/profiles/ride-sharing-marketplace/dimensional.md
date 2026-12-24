# ride-sharing-marketplace / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_date | 31 | 13 | 31 |
| dim_driver | 2040 | 13 | 2040 |
| dim_rider | 2454 | 17 | 2454 |
| dim_zone | 3 | 8 | 3 |
| fact_driver_state_history | 23378 | 5 | 2040 |
| fact_driver_zone | 5642 | 5 | 2040 |
| fact_match | 6374 | 9 | 6374 |
| fact_rider_loyalty | 4897 | 5 | 2454 |
| fact_rider_state_history | 36337 | 5 | 2454 |
| fact_zone_demand_pressure | 206 | 5 | 3 |
| fact_zone_driver_logon_multiplier | 447 | 5 | 3 |
| fact_zone_rider_signup_multiplier | 447 | 5 | 3 |
| fact_zone_supply_pressure | 1409 | 5 | 3 |

## Signatures

- fact_driver_state_history: 23378 rows over 2040 distinct driver_id
- fact_driver_zone.exited_at: 36.2 % NULL
- fact_driver_zone: 5642 rows over 2040 distinct driver_id
- fact_rider_loyalty.exited_at: 50.1 % NULL
- fact_rider_loyalty: 4897 rows over 2454 distinct rider_id
- fact_rider_state_history: 36337 rows over 2454 distinct rider_id
- fact_zone_demand_pressure: 206 rows over 3 distinct zone_id
- fact_zone_driver_logon_multiplier: 447 rows over 3 distinct zone_id
- fact_zone_rider_signup_multiplier: 447 rows over 3 distinct zone_id
- fact_zone_supply_pressure: 1409 rows over 3 distinct zone_id

## Columns over 30 % NULL

### fact_driver_zone

- exited_at (TIMESTAMP): 36.2 %

### fact_rider_loyalty

- exited_at (TIMESTAMP): 50.1 %
