# saas-billing / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| custom_tier | 28 | 9 | 4 |
| dim_account | 533 | 17 | 533 |
| dim_account_terms | 3089 | 9 | 533 |
| dim_company | 1350 | 8 | 533 |
| dim_date | 2222 | 13 | 2222 |
| dim_plan_terms | 3 | 6 | 3 |
| dim_promotion | 5 | 8 | 5 |
| dim_rate_tier | 10 | 10 | 10 |
| dim_sku | 7 | 7 | 7 |
| dim_user | 10132 | 10 | 10132 |
| dim_user_status | 24043 | 6 | 10132 |
| fact_account_engagement | 10245 | 5 | 533 |
| fact_credit | 370 | 6 | 370 |
| fact_lifecycle_interval | 7085 | 6 | 533 |
| fact_seat_lifecycle_interval | 879411 | 6 | 10132 |
| fact_usage_event | 425794 | 6 | 425794 |

## Signatures

- custom_tier.pct_of_list: 89.3 % NULL
- custom_tier.effective_to: 71.4 % NULL
- custom_tier: 28 rows over 4 distinct account_id
- dim_account_terms.allowance_override: 87.2 % NULL
- dim_account_terms: 3089 rows over 533 distinct account_id
- dim_company.valid_to: 39.5 % NULL
- dim_company.valid_to_date_key: 39.5 % NULL
- dim_company: 1350 rows over 533 distinct company_id
- dim_rate_tier.to_units: 40.0 % NULL
- dim_rate_tier.effective_to: 90.0 % NULL
- dim_rate_tier.effective_to_date_key: 90.0 % NULL
- dim_sku.flat_fee: 71.4 % NULL
- dim_user_status.valid_to: 42.1 % NULL
- dim_user_status.valid_to_date_key: 42.1 % NULL
- dim_user_status: 24043 rows over 10132 distinct user_id
- fact_account_engagement: 10245 rows over 533 distinct account_id
- fact_lifecycle_interval: 7085 rows over 533 distinct company_id
- fact_seat_lifecycle_interval: 879411 rows over 10132 distinct user_id

## Columns over 30 % NULL

### custom_tier

- pct_of_list (BIGINT): 89.3 %
- effective_to (DATE): 71.4 %

### dim_account_terms

- allowance_override (BIGINT): 87.2 %

### dim_company

- valid_to (DATE): 39.5 %
- valid_to_date_key (INTEGER): 39.5 %

### dim_rate_tier

- to_units (BIGINT): 40.0 %
- effective_to (TIMESTAMP): 90.0 %
- effective_to_date_key (INTEGER): 90.0 %

### dim_sku

- flat_fee (BIGINT): 71.4 %

### dim_user_status

- valid_to (DATE): 42.1 %
- valid_to_date_key (INTEGER): 42.1 %
