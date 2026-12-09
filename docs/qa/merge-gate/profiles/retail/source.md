# retail / source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| customer_action_products | 93201 | 4 | 89277 |
| customer_actions | 122886 | 7 | 122886 |
| customers | 11400 | 22 | 11400 |
| products | 199 | 11 | 199 |
| storefront_hosts | 1 | 5 | 1 |
| versions | 13596 | 6 | 13596 |

## Signatures

- customer_action_products: 93201 rows over 89277 distinct customer_action_id
- products.retired_at: 94.0 % NULL

## Columns over 30 % NULL

### products

- retired_at (TIMESTAMP): 94.0 %
