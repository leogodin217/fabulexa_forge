# saas-billing / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| company | 533 | 9 | 533 |
| company_hub | 533 | 27 | 533 |
| credit | 406 | 9 | 406 |
| plan_terms | 3 | 11 | 3 |
| promotion | 5 | 10 | 5 |
| rate_tier | 10 | 11 | 10 |
| sku | 7 | 11 | 7 |
| user | 9749 | 18 | 9749 |
| versions | 948682 | 6 | 948682 |

## Signatures

- company.deactivated_at: 100 % NULL
- company_hub.deactivated_at: 100 % NULL
- company_hub.allowance_override: 85.4 % NULL
- credit.deactivated_at: 100 % NULL
- plan_terms.deactivated_at: 100 % NULL
- rate_tier.deactivated_at: 90.0 % NULL
- rate_tier.to_units: 40.0 % NULL
- sku.deactivated_at: 100 % NULL
- sku.flat_fee: 71.4 % NULL
- user.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### company

- deactivated_at (TIMESTAMP): 100.0 %

### company_hub

- deactivated_at (TIMESTAMP): 100.0 %
- allowance_override (BIGINT): 85.4 %

### credit

- deactivated_at (TIMESTAMP): 100.0 %

### plan_terms

- deactivated_at (TIMESTAMP): 100.0 %

### rate_tier

- deactivated_at (TIMESTAMP): 90.0 %
- to_units (BIGINT): 40.0 %

### sku

- deactivated_at (TIMESTAMP): 100.0 %
- flat_fee (BIGINT): 71.4 %

### user

- deactivated_at (TIMESTAMP): 100.0 %
