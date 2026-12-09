# retail / base

## Tables

| table | rows | columns | distinct first column |
|---|---:|---:|---:|
| customer_actions | 122886 | 15 | 122886 |
| customers | 11400 | 30 | 11400 |
| engine__pairing | 0 | 13 | 0 |
| products | 199 | 17 | 199 |
| storefront_hosts | 1 | 13 | 1 |

## Signatures

- customer_actions.deactivated_at: 100 % NULL
- customers.deactivated_at: 100 % NULL
- engine__pairing: 0 rows
- products.retired_at: 94.0 % NULL
- storefront_hosts.deactivated_at: 100 % NULL
- storefront_hosts.origin_number: 100 % NULL

## Columns over 30 % NULL

### customer_actions

- deactivated_at (TIMESTAMP): 100.0 %

### customers

- deactivated_at (TIMESTAMP): 100.0 %

### products

- retired_at (TIMESTAMP): 94.0 %

### storefront_hosts

- deactivated_at (TIMESTAMP): 100.0 %
- origin_number (BIGINT): 100.0 %
