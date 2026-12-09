# retail / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_customer | 11400 | 15 | 11400 |
| dim_date | 1038 | 13 | 1038 |
| dim_product | 199 | 11 | 199 |
| dim_storefront | 119 | 5 | 1 |
| fact_customer_action | 122886 | 10 | 122886 |
| fact_product_comparison | 7848 | 6 | 3924 |

## Signatures

- dim_product.retired_at: 94.0 % NULL
- dim_storefront: 119 rows over 1 distinct storefront_id
- fact_customer_action.product_id: 30.5 % NULL
- fact_product_comparison: 7848 rows over 3924 distinct action_id

## Columns over 30 % NULL

### dim_product

- retired_at (TIMESTAMP): 94.0 %

### fact_customer_action

- product_id (VARCHAR): 30.5 %
