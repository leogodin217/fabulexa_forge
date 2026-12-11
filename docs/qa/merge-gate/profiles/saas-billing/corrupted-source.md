# saas-billing / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| company | 533 | 28 | 533 |
| credit | 370 | 9 | 370 |
| decision | 425797 | 11 | 425794 |
| pairing | 0 | 10 | 0 |
| plan_terms | 3 | 11 | 3 |
| promotion | 5 | 10 | 5 |
| rate_tier | 10 | 11 | 10 |
| sku | 7 | 11 | 7 |
| user | 10132 | 18 | 10132 |
| versions | 854690 | 6 | 854690 |

## Signatures

- company.deactivated_at: 100 % NULL
- company.allowance_override: 87.1 % NULL
- credit.deactivated_at: 100 % NULL
- decision.deactivated_at: 100 % NULL
- decision: 425797 rows over 425794 distinct id
- pairing: 0 rows
- plan_terms.deactivated_at: 100 % NULL
- rate_tier.deactivated_at: 90.0 % NULL
- rate_tier.to_units: 40.0 % NULL
- sku.deactivated_at: 100 % NULL
- sku.flat_fee: 71.4 % NULL
- user.deactivated_at: 100 % NULL

## Columns over 30 % NULL

### company

- deactivated_at (TIMESTAMP): 100.0 %
- allowance_override (BIGINT): 87.1 %

### credit

- deactivated_at (TIMESTAMP): 100.0 %

### decision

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
