# retail / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| customer_action_products | 93201 | 4 | 89272 |
| customer_actions | 122889 | 7 | 122880 |
| customers | 11400 | 22 | 11400 |
| products | 199 | 11 | 199 |
| storefront_hosts | 1 | 5 | 1 |
| versions | 13537 | 6 | 13537 |

## Signatures

- customer_action_products: 93201 rows over 89272 distinct customer_action_id
- customer_actions: 122889 rows over 122880 distinct id
- products.retired_at: 94.0 % NULL

## Columns over 30 % NULL

### products

- retired_at (TIMESTAMP): 94.0 %
