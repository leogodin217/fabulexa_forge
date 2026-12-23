# retail / corrupted-source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| customer_action_products | 98114 | 4 | 94067 |
| customer_actions | 128868 | 7 | 128858 |
| customers | 11447 | 22 | 11447 |
| products | 199 | 11 | 199 |
| storefront_hosts | 1 | 6 | 1 |
| versions | 13755 | 6 | 13755 |

## Signatures

- customer_action_products: 98114 rows over 94067 distinct customer_action_id
- customer_actions: 128868 rows over 128858 distinct id
- products.retired_at: 94.0 % NULL

## Columns over 30 % NULL

### products

- retired_at (TIMESTAMP): 94.0 %
