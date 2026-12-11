# retail / source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| customer_action_products | 93721 | 4 | 89780 |
| customer_actions | 123565 | 7 | 123565 |
| customers | 11447 | 22 | 11447 |
| products | 199 | 11 | 199 |
| storefront_hosts | 1 | 5 | 1 |
| versions | 13668 | 6 | 13668 |

## Signatures

- customer_action_products: 93721 rows over 89780 distinct customer_action_id
- products.retired_at: 94.0 % NULL

## Columns over 30 % NULL

### products

- retired_at (TIMESTAMP): 94.0 %
