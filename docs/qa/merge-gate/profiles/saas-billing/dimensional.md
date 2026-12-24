# saas-billing / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| custom_tier | 28 | 9 | 4 |
| dim_account | 533 | 17 | 533 |
| dim_account_terms | 3094 | 9 | 533 |
| dim_company | 1624 | 8 | 533 |
| dim_date | 2222 | 13 | 2222 |
| dim_plan_terms | 3 | 6 | 3 |
| dim_promotion | 5 | 8 | 5 |
| dim_rate_tier | 10 | 10 | 10 |
| dim_sku | 7 | 7 | 7 |
| dim_user | 10281 | 9 | 10281 |
| dim_user_status | 24351 | 6 | 10281 |
| fact_account_engagement | 8948 | 5 | 533 |
| fact_company_status_history | 7366 | 6 | 533 |
| fact_credit | 370 | 6 | 370 |
| fact_usage_event | 432720 | 6 | 432720 |
| fact_user_status_history | 889741 | 6 | 10281 |

## Signatures

- custom_tier.pct_of_list: 89.3 % NULL
- custom_tier.effective_to: 71.4 % NULL
- custom_tier: 28 rows over 4 distinct account_id
- dim_account_terms.included_units_per_seat_override: 87.1 % NULL
- dim_account_terms: 3094 rows over 533 distinct account_id
- dim_company.valid_to: 32.8 % NULL
- dim_company.valid_to_date_key: 32.8 % NULL
- dim_company: 1624 rows over 533 distinct company_id
- dim_rate_tier.to_units: 40.0 % NULL
- dim_rate_tier.effective_to: 90.0 % NULL
- dim_rate_tier.effective_to_date_key: 90.0 % NULL
- dim_sku.flat_fee: 71.4 % NULL
- dim_user_status.valid_to: 42.2 % NULL
- dim_user_status.valid_to_date_key: 42.2 % NULL
- dim_user_status: 24351 rows over 10281 distinct user_id
- fact_account_engagement: 8948 rows over 533 distinct account_id
- fact_company_status_history: 7366 rows over 533 distinct company_id
- fact_user_status_history: 889741 rows over 10281 distinct user_id

## Columns over 30 % NULL

### custom_tier

- pct_of_list (BIGINT): 89.3 %
- effective_to (DATE): 71.4 %

### dim_account_terms

- included_units_per_seat_override (BIGINT): 87.1 %

### dim_company

- valid_to (TIMESTAMP): 32.8 %
- valid_to_date_key (INTEGER): 32.8 %

### dim_rate_tier

- to_units (BIGINT): 40.0 %
- effective_to (TIMESTAMP): 90.0 %
- effective_to_date_key (INTEGER): 90.0 %

### dim_sku

- flat_fee (BIGINT): 71.4 %

### dim_user_status

- valid_to (TIMESTAMP): 42.2 %
- valid_to_date_key (INTEGER): 42.2 %
