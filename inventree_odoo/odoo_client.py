"""
Thin wrapper around Odoo's external XML-RPC API.

Odoo exposes three endpoints over XML-RPC:
  - /xmlrpc/2/common  -> authentication
  - /xmlrpc/2/object  -> generic model CRUD (execute_kw)
  - /xmlrpc/2/db      -> database management (not needed here)

Docs: https://www.odoo.com/documentation/latest/developer/reference/external_api.html
"""

import xmlrpc.client
from typing import Any


class OdooError(Exception):
    pass


class OdooClient:
    def __init__(self, url: str, db: str, username: str, api_key: str):
        self.url = url.rstrip("/")
        self.db = db
        self.username = username
        self.api_key = api_key

        self._common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common")
        self._models = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object")
        self.uid = None

    def authenticate(self) -> int:
        self.uid = self._common.authenticate(self.db, self.username, self.api_key, {})
        if not self.uid:
            raise OdooError("Odoo authentication failed - check url/db/username/api_key")
        return self.uid

    def _ensure_auth(self):
        if self.uid is None:
            self.authenticate()

    def execute(self, model: str, method: str, *args, **kwargs) -> Any:
        self._ensure_auth()
        return self._models.execute_kw(
            self.db, self.uid, self.api_key, model, method, list(args), kwargs
        )

    # --- Convenience helpers -------------------------------------------------

    def search_read(self, model: str, domain: list, fields: list[str] | None = None,
                     limit: int | None = None) -> list[dict]:
        kwargs = {}
        if fields:
            kwargs["fields"] = fields
        if limit:
            kwargs["limit"] = limit
        return self.execute(model, "search_read", domain, **kwargs)

    def create(self, model: str, values: dict) -> int:
        return self.execute(model, "create", values)

    def write(self, model: str, ids: list[int], values: dict) -> bool:
        return self.execute(model, "write", ids, values)

    def find_or_create_product(self, default_code: str, name: str, list_price: float = 0.0,
                                product_type: str = "consu") -> int:
        """Match an InvenTree part to an Odoo product.product via internal reference (default_code).
        product_type valid values vary by Odoo edition/version - check via fields_get on
        product.template if unsure ('consu' = Goods, though the exact value may vary by version/edition)."""
        existing = self.search_read(
            "product.product", [["default_code", "=", default_code]], ["id"], limit=1
        )
        if existing:
            return existing[0]["id"]
        return self.create(
            "product.product",
            {
                "name": name,
                "default_code": default_code,
                "type": product_type,
                "list_price": list_price,
            },
        )

    def set_stock_quantity(self, product_id: int, location_id: int, quantity: float) -> None:
        """
        Force on-hand quantity for a product at a location using stock.quant.
        This treats Odoo as a *follower* of InvenTree's stock truth.
        """
        existing = self.search_read(
            "stock.quant",
            [["product_id", "=", product_id], ["location_id", "=", location_id]],
            ["id", "quantity"],
            limit=1,
        )
        if existing:
            self.write("stock.quant", [existing[0]["id"]], {"inventory_quantity": quantity})
            self.execute("stock.quant", "action_apply_inventory", [existing[0]["id"]])
        else:
            quant_id = self.create(
                "stock.quant",
                {
                    "product_id": product_id,
                    "location_id": location_id,
                    "inventory_quantity": quantity,
                },
            )
            self.execute("stock.quant", "action_apply_inventory", [quant_id])

    def create_purchase_order(self, partner_id: int, lines: list[dict]) -> int:
        """
        lines: [{"product_id": int, "name": str, "product_qty": float, "price_unit": float}, ...]
        """
        order_lines = [
            (0, 0, {
                "product_id": l["product_id"],
                "name": l["name"],
                "product_qty": l["product_qty"],
                "price_unit": l.get("price_unit", 0.0),
            })
            for l in lines
        ]
        return self.create(
            "purchase.order",
            {"partner_id": partner_id, "order_line": order_lines},
        )

    def get_open_purchase_orders(self, partner_id: int) -> list[dict]:
        return self.search_read(
            "purchase.order",
            [["partner_id", "=", partner_id], ["state", "in", ["purchase", "done"]]],
            ["id", "name", "state", "order_line"],
        )
