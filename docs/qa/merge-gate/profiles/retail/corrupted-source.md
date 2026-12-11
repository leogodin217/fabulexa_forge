# retail / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| customer_action_products | 93721 | 4 | 89774 |
| customer_actions | 123568 | 7 | 123558 |
| customers | 11447 | 22 | 11447 |
| products | 199 | 11 | 199 |
| storefront_hosts | 1 | 5 | 1 |
| versions | 13604 | 6 | 13604 |

## Signatures

- customer_action_products: 93721 rows over 89774 distinct customer_action_id
- customer_actions: 123568 rows over 123558 distinct id
- products.retired_at: 94.0 % NULL

## Columns over 30 % NULL

### products

- retired_at (TIMESTAMP): 94.0 %
