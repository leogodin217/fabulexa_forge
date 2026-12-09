# saas-billing / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| custom_tier | 28 | 9 | 4 |
| dim_account | 533 | 17 | 533 |
| dim_account_terms | 3101 | 9 | 533 |
| dim_company | 1360 | 8 | 533 |
| dim_date | 2222 | 13 | 2222 |
| dim_plan_terms | 3 | 6 | 3 |
| dim_promotion | 5 | 8 | 5 |
| dim_rate_tier | 10 | 10 | 10 |
| dim_sku | 7 | 7 | 7 |
| dim_user | 9749 | 9 | 9749 |
| dim_user_status | 25567 | 6 | 9749 |
| fact_account_engagement | 10929 | 5 | 533 |
| fact_credit | 406 | 6 | 406 |
| fact_lifecycle_interval | 7119 | 6 | 533 |
| fact_seat_lifecycle_interval | 974260 | 6 | 9749 |
| fact_usage_event | 474354 | 6 | 474354 |

## Signatures

- custom_tier.pct_of_list: 89.3 % NULL
- custom_tier.effective_to: 50.0 % NULL
- custom_tier: 28 rows over 4 distinct account_id
- dim_account_terms.allowance_override: 85.1 % NULL
- dim_account_terms: 3101 rows over 533 distinct account_id
- dim_company.valid_to: 39.2 % NULL
- dim_company.valid_to_date_key: 39.2 % NULL
- dim_company: 1360 rows over 533 distinct company_id
- dim_rate_tier.to_units: 40.0 % NULL
- dim_rate_tier.effective_to: 90.0 % NULL
- dim_rate_tier.effective_to_date_key: 90.0 % NULL
- dim_sku.flat_fee: 71.4 % NULL
- dim_user_status.valid_to: 38.1 % NULL
- dim_user_status.valid_to_date_key: 38.1 % NULL
- dim_user_status: 25567 rows over 9749 distinct user_id
- fact_account_engagement: 10929 rows over 533 distinct account_id
- fact_lifecycle_interval: 7119 rows over 533 distinct company_id
- fact_seat_lifecycle_interval: 974260 rows over 9749 distinct user_id

## Columns over 30 % NULL

### custom_tier

- pct_of_list (BIGINT): 89.3 %
- effective_to (DATE): 50.0 %

### dim_account_terms

- allowance_override (BIGINT): 85.1 %

### dim_company

- valid_to (DATE): 39.2 %
- valid_to_date_key (INTEGER): 39.2 %

### dim_rate_tier

- to_units (BIGINT): 40.0 %
- effective_to (TIMESTAMP): 90.0 %
- effective_to_date_key (INTEGER): 90.0 %

### dim_sku

- flat_fee (BIGINT): 71.4 %

### dim_user_status

- valid_to (DATE): 38.1 %
- valid_to_date_key (INTEGER): 38.1 %
