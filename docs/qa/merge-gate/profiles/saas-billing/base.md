# saas-billing / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| company | 533 | 28 | 533 |
| credit | 370 | 10 | 370 |
| engine__decision | 425794 | 12 | 425794 |
| engine__pairing | 0 | 12 | 0 |
| plan_terms | 3 | 11 | 3 |
| promotion | 5 | 11 | 5 |
| rate_tier | 10 | 12 | 10 |
| sku | 7 | 11 | 7 |
| user | 10132 | 19 | 10132 |

## Signatures

- company.deactivated_at: 100 % NULL
- company.prop__allowance_override: 87.1 % NULL
- credit.deactivated_at: 100 % NULL
- engine__decision.deactivated_at: 100 % NULL
- engine__pairing: 0 rows
- plan_terms.deactivated_at: 100 % NULL
- rate_tier.deactivated_at: 90.0 % NULL
- rate_tier.prop__to_units: 40.0 % NULL
- sku.deactivated_at: 100 % NULL
- sku.prop__flat_fee: 71.4 % NULL
- user.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### company

- deactivated_at (TIMESTAMP): 100.0 %
- prop__allowance_override (BIGINT): 87.1 %

### credit

- deactivated_at (TIMESTAMP): 100.0 %

### engine__decision

- deactivated_at (TIMESTAMP): 100.0 %

### plan_terms

- deactivated_at (TIMESTAMP): 100.0 %

### rate_tier

- deactivated_at (TIMESTAMP): 90.0 %
- prop__to_units (BIGINT): 40.0 %

### sku

- deactivated_at (TIMESTAMP): 100.0 %
- prop__flat_fee (BIGINT): 71.4 %

### user

- deactivated_at (TIMESTAMP): 100.0 %
