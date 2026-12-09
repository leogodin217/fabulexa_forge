# ride-sharing-marketplace / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_date | 31 | 13 | 31 |
| dim_driver | 2162 | 13 | 2162 |
| dim_rider | 2369 | 17 | 2369 |
| dim_zone | 3 | 6 | 3 |
| fact_driver_journey | 23203 | 5 | 2162 |
| fact_match | 6233 | 9 | 6233 |
| fact_rider_journey | 35607 | 5 | 2369 |
| fact_rider_loyalty | 4824 | 5 | 2369 |
| fact_zone_demand_pressure | 620 | 5 | 3 |
| fact_zone_supply_pressure | 1328 | 5 | 3 |

## Signatures

- fact_driver_journey: 23203 rows over 2162 distinct driver_id
- fact_rider_journey: 35607 rows over 2369 distinct rider_id
- fact_rider_loyalty.exited_at: 49.1 % NULL
- fact_rider_loyalty: 4824 rows over 2369 distinct rider_id
- fact_zone_demand_pressure: 620 rows over 3 distinct zone_id
- fact_zone_supply_pressure: 1328 rows over 3 distinct zone_id

## Columns over 30 % NULL

### fact_rider_loyalty

- exited_at (TIMESTAMP): 49.1 %
