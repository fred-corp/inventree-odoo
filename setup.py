import setuptools

setuptools.setup(
    name="inventree-odoo",
    version="0.0.1",
    description="InvenTree plugin to sync stock and purchase orders with Odoo",
    author="fred-corp",
    packages=setuptools.find_packages(),
    install_requires=[],  # xmlrpc.client is stdlib, no extra deps needed
    entry_points={
        "inventree_plugins": [
            "InvenTreeOdooPlugin = inventree_odoo.core:InvenTreeOdooPlugin",
        ]
    },
)
