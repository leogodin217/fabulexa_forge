# retail / dimensional

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| dim_customer | 11447 | 15 | 11447 |
| dim_date | 1038 | 13 | 1038 |
| dim_product | 199 | 11 | 199 |
| dim_product_comparison | 4045 | 2 | 4045 |
| dim_storefront | 125 | 6 | 1 |
| fact_customer_action | 128865 | 10 | 128865 |
| fact_product_comparison | 8090 | 6 | 4045 |

## Signatures

- dim_product.retired_at: 94.0 % NULL
- dim_storefront: 125 rows over 1 distinct storefront_id
- fact_customer_action.product_id: 30.1 % NULL
- fact_product_comparison: 8090 rows over 4045 distinct action_id

## Columns over 30 % NULL

### dim_product

- retired_at (TIMESTAMP): 94.0 %

### fact_customer_action

- product_id (VARCHAR): 30.1 %
