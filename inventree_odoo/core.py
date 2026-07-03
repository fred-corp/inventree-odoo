"""
InvenTreeOdooPlugin

Keeps InvenTree as the source of truth for stock quantities and pushes
relevant data to Odoo:
  - Stock levels (InvenTree -> Odoo, one-way, via scheduled task)
  - Purchase orders (triggered from InvenTree when stock falls below a
    part's minimum, created in Odoo as purchase.order)
  - Receipts (Odoo purchase order "done" -> InvenTree stock receipt),
    via webhook/event, so partial bidirectionality is possible without
    making Odoo authoritative for on-hand quantity.

Modeled on the structure of inventree_lectronz (30350n/inventree_lectronz),
which uses the same Schedule/Settings/Event plugin mixins.
"""

import logging

from plugin import InvenTreePlugin
from plugin.mixins import ScheduleMixin, SettingsMixin, EventMixin

from part.models import Part

from .odoo_client import OdooClient

logger = logging.getLogger("inventree")


class InvenTreeOdooPlugin(ScheduleMixin, SettingsMixin, EventMixin, InvenTreePlugin):

    NAME = "InvenTreeOdoo"
    SLUG = "inventree-odoo"
    TITLE = "InvenTree Odoo Connector"
    DESCRIPTION = "Sync stock levels and purchase orders between InvenTree and Odoo"
    VERSION = "0.1.0"
    AUTHOR = "fred-corp"

    # --- Settings, configured in InvenTree admin under Plugin Settings -------
    SETTINGS = {
        "ODOO_URL": {
            "name": "Odoo URL",
            "description": "Base URL of the Odoo instance, e.g. https://odoo.example.com",
            "default": "",
        },
        "ODOO_DB": {
            "name": "Odoo Database",
            "description": "Odoo database name",
            "default": "",
        },
        "ODOO_USERNAME": {
            "name": "Odoo Username",
            "description": "Odoo login (usually an email)",
            "default": "",
        },
        "ODOO_API_KEY": {
            "name": "Odoo API Key",
            "description": "Odoo API key (Settings > Account Security > API Keys)",
            "default": "",
            "protected": True,
        },
        "ODOO_WAREHOUSE_LOCATION_ID": {
            "name": "Odoo Stock Location ID",
            "description": "ID of the stock.location in Odoo representing this InvenTree warehouse",
            "default": "",
        },
        "ODOO_SUPPLIER_PARTNER_ID": {
            "name": "Default Supplier Partner ID",
            "description": "Default res.partner ID used when auto-creating purchase orders",
            "default": "",
        },
        "ODOO_PRODUCT_TYPE": {
            "name": "Odoo Product Type",
            "description": "Value for product.template.type when creating new products. "
                           "Run fields_get on product.template to find valid values for your Odoo instance "
                           "('consu' = Goods, though the exact value may vary by version/edition).",
            "default": "consu",
        },
        "AUTO_CREATE_PURCHASE_ORDERS": {
            "name": "Auto-create Purchase Orders",
            "description": "Automatically create an Odoo PO when a part drops below its minimum stock",
            "validator": bool,
            "default": False,
        },
    }

    # --- Scheduled tasks -------------------------------------------------------
    # ScheduleMixin registers these with InvenTree's background worker (django-q).
    SCHEDULED_TASKS = {
        "sync_stock_to_odoo": {
            "func": "sync_stock_to_odoo",
            "schedule": "H",  # hourly; adjust to "I" (minutes) + interval if you need tighter sync
        },
        "check_low_stock": {
            "func": "check_low_stock",
            "schedule": "H",
        },
    }

    # --- Internal helpers --------------------------------------------------

    def get_odoo_client(self) -> OdooClient:
        client = OdooClient(
            url=self.get_setting("ODOO_URL"),
            db=self.get_setting("ODOO_DB"),
            username=self.get_setting("ODOO_USERNAME"),
            api_key=self.get_setting("ODOO_API_KEY"),
        )
        client.authenticate()
        return client

    def get_synced_parts(self):
        """
        Parts eligible for Odoo sync: active parts with the salable flag set.
        This maps directly to InvenTree's built-in Part.salable field, which
        is already the right semantic ("this part is sold to customers") and
        requires no additional tagging or manual setup.
        """
        return Part.objects.filter(active=True, salable=True)

    # --- Scheduled task implementations ------------------------------------

    def sync_stock_to_odoo(self):
        """Push current InvenTree on-hand quantity for every tagged part to Odoo."""
        client = self.get_odoo_client()
        location_id = int(self.get_setting("ODOO_WAREHOUSE_LOCATION_ID"))

        parts = self.get_synced_parts()

        for part in parts:
            if not part.IPN:
                logger.warning(f"[inventree-odoo] Part '{part.name}' has no IPN, skipping Odoo sync")
                continue

            product_id = client.find_or_create_product(
                default_code=part.IPN,
                name=part.full_name,
                product_type=self.get_setting("ODOO_PRODUCT_TYPE"),
            )

            total_stock = part.total_stock

            try:
                client.set_stock_quantity(product_id, location_id, float(total_stock))
                logger.info(f"[inventree-odoo] Synced {part.IPN}: {total_stock} units -> Odoo")
            except Exception as exc:
                logger.error(f"[inventree-odoo] Failed to sync {part.IPN}: {exc}")

    def check_low_stock(self):
        """Look for parts below their minimum stock level and optionally raise a PO in Odoo."""
        if not self.get_setting("AUTO_CREATE_PURCHASE_ORDERS"):
            return

        client = self.get_odoo_client()
        supplier_id = int(self.get_setting("ODOO_SUPPLIER_PARTNER_ID"))

        low_stock_parts = [
            p for p in self.get_synced_parts()
            if p.minimum_stock and p.total_stock < p.minimum_stock
        ]

        if not low_stock_parts:
            return

        lines = []
        for part in low_stock_parts:
            if not part.IPN:
                continue
            product_id = client.find_or_create_product(part.IPN, part.full_name,
                                                        product_type=self.get_setting("ODOO_PRODUCT_TYPE"))
            qty_to_order = max(part.minimum_stock - part.total_stock, 0)
            if qty_to_order <= 0:
                continue
            lines.append({
                "product_id": product_id,
                "name": part.full_name,
                "product_qty": float(qty_to_order),
            })

        if lines:
            po_id = client.create_purchase_order(supplier_id, lines)
            logger.info(f"[inventree-odoo] Created Odoo purchase order {po_id} for {len(lines)} parts")

    # --- Event hooks ---------------------------------------------------------
    # EventMixin lets us react immediately to InvenTree events instead of
    # waiting for the next scheduled sync, e.g. when a stock item is received
    # against a purchase order created on the InvenTree side, or when stock
    # is manually adjusted.

    def wants_process_event(self, event: str) -> bool:
        return event in ("stockitem.created", "stockitem.deleted", "part.saved")

    def process_event(self, event: str, *args, **kwargs):
        # Keep this lightweight - just flag for resync rather than calling
        # Odoo synchronously inside the event hook, to avoid blocking the
        # request/transaction that triggered the event.
        logger.debug(f"[inventree-odoo] Event received: {event}, will pick up on next scheduled sync")
