# saas-billing / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| company | 533 | 11 | 533 |
| company_hub | 533 | 30 | 533 |
| credit | 406 | 12 | 406 |
| engine__decision | 474354 | 14 | 474354 |
| engine__pairing | 0 | 14 | 0 |
| plan_terms | 3 | 13 | 3 |
| promotion | 5 | 13 | 5 |
| rate_tier | 10 | 14 | 10 |
| sku | 7 | 13 | 7 |
| user | 9749 | 21 | 9749 |

## Signatures

- company.deactivated_at: 100 % NULL
- company_hub.deactivated_at: 100 % NULL
- company_hub.prop__allowance_override: 85.4 % NULL
- credit.deactivated_at: 100 % NULL
- engine__decision.deactivated_at: 100 % NULL
- engine__pairing: 0 rows
- plan_terms.deactivated_at: 100 % NULL
- plan_terms.origin_number: 100 % NULL
- promotion.origin_number: 100 % NULL
- rate_tier.deactivated_at: 90.0 % NULL
- rate_tier.origin_number: 100 % NULL
- rate_tier.prop__to_units: 40.0 % NULL
- sku.deactivated_at: 100 % NULL
- sku.origin_number: 100 % NULL
- sku.prop__flat_fee: 71.4 % NULL
- user.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### company

- deactivated_at (TIMESTAMP): 100.0 %

### company_hub

- deactivated_at (TIMESTAMP): 100.0 %
- prop__allowance_override (BIGINT): 85.4 %

### credit

- deactivated_at (TIMESTAMP): 100.0 %

### engine__decision

- deactivated_at (TIMESTAMP): 100.0 %

### plan_terms

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %

### promotion

- origin_number (BIGINT): 100.0 %

### rate_tier

- deactivated_at (TIMESTAMP): 90.0 %
- origin_number (BIGINT): 100.0 %
- prop__to_units (BIGINT): 40.0 %

### sku

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %
- prop__flat_fee (BIGINT): 71.4 %

### user

- deactivated_at (TIMESTAMP): 100.0 %
