# inventree-odoo

InvenTree plugin that keeps InvenTree as the **source of truth for stock
quantities** and syncs a one-way (or lightly bidirectional) feed to Odoo:

- Hourly: push on-hand quantity for every active part to the corresponding
  `product.product` in Odoo (matched on Internal Part Number / `default_code`).
- Hourly: check parts below their minimum stock level and, if enabled,
  auto-create a `purchase.order` in Odoo against a default supplier.
- Event hooks for stock item creation/deletion are wired up so future work
  can push immediate deltas instead of waiting for the hourly sync.

This intentionally does **not** let Odoo write stock quantities back into
InvenTree. If you need Odoo-side stock adjustments to flow back, that should
be a deliberate, separate sync path (e.g. only for goods receipt against a
PO that originated in Odoo) rather than two systems fighting over the same
number.

## Install

```bash
pip install -e .
```

Then in InvenTree: Settings > Plugins > enable "InvenTreeOdoo", restart the
InvenTree worker/server, and configure the plugin settings (Odoo URL, DB,
username, API key, target stock location ID, default supplier partner ID).

## Requirements on the InvenTree side

Enable the `Schedule` and `Event` plugin integrations under
Settings > Plugins > Plugin Settings, same as required for
`inventree_lectronz`.

## Odoo side

- Create an API key for the integration user: Settings > Users > (user) >
  Account Security > API Keys.
- Find the `stock.location` ID for the warehouse you want InvenTree to write
  into (Inventory > Configuration > Locations, ID visible in the URL or via
  Settings > Technical > Database Structure).
- Parts are matched by InvenTree's IPN against Odoo's `default_code` field —
  make sure your InvenTree parts have IPNs set, or matching will silently
  skip them (a warning is logged).

## Design notes

- Stock sync direction: InvenTree -> Odoo only. Odoo's `stock.quant` is
  force-set via `action_apply_inventory`, which is the same mechanism Odoo's
  own UI uses for manual inventory adjustments.
- Purchase order sync direction: InvenTree -> Odoo only (creation). Pulling
  PO status/receipts back into InvenTree is a natural next step but isn't
  implemented in this skeleton — see `get_open_purchase_orders` in
  `odoo_client.py` as the starting point.
- This plugin deliberately does not touch sales orders or customers — that's
  the responsibility of the separate `lectronz-odoo-connector` service, so a
  bug in one doesn't take down the other.

## License & Acknowledgements

Made with ❤️, lots of ☕️, and lack of 🛌  
Published under CreativeCommons BY-SA 4.0

[![Creative Commons License](https://i.creativecommons.org/l/by-sa/4.0/88x31.png)](http://creativecommons.org/licenses/by-sa/4.0/)  
This work is licensed under a [Creative Commons Attribution-ShareAlike 4.0 International License](http://creativecommons.org/licenses/by-sa/4.0/).
