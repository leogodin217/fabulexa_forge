# retail / source

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| customer_action_products | 98114 | 4 | 94069 |
| customer_actions | 128865 | 8 | 128865 |
| customers | 11447 | 22 | 11447 |
| products | 199 | 11 | 199 |
| storefront_hosts | 1 | 6 | 1 |
| versions | 13781 | 6 | 13781 |

## Signatures

- customer_action_products: 98114 rows over 94069 distinct customer_action_id
- products.retired_at: 94.0 % NULL

## Columns over 30 % NULL

### products

- retired_at (TIMESTAMP): 94.0 %
