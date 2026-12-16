"""Run: python -m unittest discover -s tests -v

Set RUN_POSTGRES_TESTS=1 for connection-local temporary-table tests.
Also set RUN_POSTGRES_CONCURRENCY=1 for shared test-schema tests, using a
separate test database account with CREATE privilege. Never uses business tables.
"""
import os
import unittest
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest.mock import patch, Mock

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from httpx import Response as TestResponse
from psycopg import sql

import database
import main
import accounts
import auth
from fastapi import HTTPException, Response


@contextmanager
def patch_workflow_connections(replacement=None):
    """Keep every extracted workflow on the test connection, never the live database."""
    import importlib
    # FastAPI can store included routers lazily, so app.routes is not a flat
    # list of workflow endpoints. Patch each workflow explicitly.
    modules = {'main', 'products', 'inventory', 'stock_receipts', 'stock_transfers',
               'customers', 'sales', 'sale_corrections', 'credit', 'reconciliations',
               'stock_adjustments', 'reports'}
    replacement = replacement if replacement is not None else Mock()
    with ExitStack() as stack:
        for name in modules - {'auth', 'accounts'}:
            module = importlib.import_module(name)
            if hasattr(module, 'db_connection'):
                stack.enter_context(patch.object(module, 'db_connection', replacement))
        yield replacement


class ValidationTests(unittest.TestCase):
    def setUp(self):
        # Stock validation tests isolate business logic; auth has its own suite.
        self.override = patch.dict(main.app.dependency_overrides, {
            auth.get_current_user: lambda: {"id": 1, "role": "manager", "username": "tester"}
        })
        self.override.start()
        self.addCleanup(self.override.stop)

    def test_stock_endpoints_require_uuid_key_without_connection(self):
        for route, body in (
            ("/stock-receipts", dict(branch_id=1, product_id=1, quantity=1)),
            ("/stock-transfers", dict(source_branch_id=1, destination_branch_id=2, product_id=1, quantity=1)),
        ):
            with patch_workflow_connections() as connection:
                for headers in ({}, {"Idempotency-Key": "not-a-uuid"}):
                    self.assertEqual(TestClient(main.app).post(route, json=body, headers=headers).status_code, 422)
                connection.assert_not_called()

    def test_history_rejects_invalid_filters_without_connection(self):
        with patch_workflow_connections() as connection:
            for query in ("branch_id=0", "product_id=-1", "limit=0", "limit=501",
                          "offset=-1", "branch_id=2147483648", "limit=abc"):
                self.assertEqual(TestClient(main.app).get("/stock-movements?" + query).status_code, 422)
            connection.assert_not_called()

    def test_invalid_numbers_never_open_connection(self):
        client = TestClient(main.app)
        for route, payload, fields in (
            ("/stock-receipts", dict(branch_id=1, product_id=1, quantity=1),
             ("branch_id", "product_id", "quantity")),
            ("/stock-transfers", dict(source_branch_id=1, destination_branch_id=2,
                                     product_id=1, quantity=1),
             ("source_branch_id", "destination_branch_id", "product_id", "quantity")),
        ):
            with patch_workflow_connections() as connection:
                for field in fields:
                    for value in (0, -1, True, 1.5, "1", 2147483648, None):
                        with self.subTest(route=route, field=field, value=value):
                            response = client.post(route, json={**payload, field: value},
                                                   headers={"Idempotency-Key": str(uuid.uuid4())})
                            self.assertEqual(response.status_code, 422)
                connection.assert_not_called()

    def test_same_branch_never_opens_connection(self):
        with patch_workflow_connections() as connection:
            response = TestClient(main.app).post("/stock-transfers", headers={"Idempotency-Key": str(uuid.uuid4())}, json=dict(
                source_branch_id=1, destination_branch_id=1, product_id=1, quantity=1))
            self.assertEqual(response.status_code, 422)
            connection.assert_not_called()


@unittest.skipUnless(os.getenv("RUN_POSTGRES_TESTS") == "1", "PostgreSQL tests are opt-in")
class PostgresStockTests(unittest.TestCase):
    table_creation = "CREATE TEMP TABLE"

    def prepare_namespace(self):
        self.connection.execute("SET search_path TO pg_temp")

    def setUp(self):
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        self.connection = database.get_connection()
        self.addCleanup(self.connection.close)
        # No public schema fallback: unqualified application SQL can only see
        # our temporary tables. Setup failure aborts the test before any request.
        self.prepare_namespace()
        self.connection.execute("SET statement_timeout TO '10s'")
        self.connection.execute("""
            CREATE TEMP TABLE branches (id INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT 'Branch', type TEXT NOT NULL DEFAULT 'General');
            CREATE TEMP TABLE products (id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, is_active BOOLEAN NOT NULL DEFAULT TRUE, name TEXT NOT NULL DEFAULT 'Feed', category TEXT NOT NULL DEFAULT 'Feed', base_unit TEXT NOT NULL DEFAULT 'bag');
            CREATE TEMP TABLE inventory (
                id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                branch_id INTEGER NOT NULL REFERENCES pg_temp.branches(id),
                product_id INTEGER NOT NULL REFERENCES pg_temp.products(id),
                quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
                CONSTRAINT unique_branch_product UNIQUE (branch_id, product_id)
            );
            CREATE TEMP TABLE stock_movements (
                id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                branch_id INTEGER NOT NULL REFERENCES pg_temp.branches(id),
                product_id INTEGER NOT NULL REFERENCES pg_temp.products(id),
                quantity_change INTEGER NOT NULL CHECK (quantity_change <> 0),
                movement_type VARCHAR(30) NOT NULL,
                notes TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            INSERT INTO branches (id) VALUES (1), (2);
            INSERT INTO products (id, is_active) VALUES (1, TRUE), (2, FALSE);
            SELECT setval(pg_get_serial_sequence('products', 'id'), 2);
            INSERT INTO inventory (branch_id, product_id, quantity) VALUES (1, 1, 50);
        """.replace("CREATE TEMP TABLE", self.table_creation).replace("pg_temp.", ""))
        # Exercise the real migration definition, adapted only for temporary tables.
        migration = (Path(__file__).resolve().parents[2] / "docs/stock_requests_schema.sql").read_text()
        self.connection.execute(migration.replace("BEGIN;", "").replace("COMMIT;", "")
                                .replace("CREATE TABLE", "CREATE TEMP TABLE"))
        auth_migration = (Path(__file__).resolve().parents[2] / "docs/auth_schema.sql").read_text()
        self.connection.execute(auth_migration.replace("BEGIN;", "").replace("COMMIT;", "")
                                .replace("CREATE TABLE", "CREATE TEMP TABLE"))
        management_migration = (Path(__file__).resolve().parents[2] / "docs/account_management_schema.sql").read_text()
        self.connection.execute(management_migration.replace("BEGIN;", "").replace("COMMIT;", "")
                                .replace("CREATE TABLE", "CREATE TEMP TABLE"))
        branch_migration = (Path(__file__).resolve().parents[2] / "docs/branch_transfers_schema.sql").read_text()
        self.connection.execute(branch_migration.replace("BEGIN;", "").replace("COMMIT;", "")
                                .replace("CREATE TABLE", "CREATE TEMP TABLE"))
        sales_migration = (Path(__file__).resolve().parents[2] / 'docs/sales_pricing_schema.sql').read_text()
        self.connection.execute(sales_migration.replace('BEGIN;', '').replace('COMMIT;', '')
                                .replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        payment_migration = (Path(__file__).resolve().parents[2] / 'docs/sale_payments_schema.sql').read_text()
        self.connection.execute(payment_migration.replace('BEGIN;', '').replace('COMMIT;', ''))
        reconciliation_migration = (Path(__file__).resolve().parents[2] / 'docs/reconciliation_schema.sql').read_text()
        self.connection.execute(reconciliation_migration.replace('BEGIN;', '').replace('COMMIT;', '')
                                .replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        checkout_migration = (Path(__file__).resolve().parents[2] / 'docs/checkout_schema.sql').read_text()
        self.connection.execute(checkout_migration.replace('BEGIN;', '').replace('COMMIT;', '')
                                .replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        correction_migration = (Path(__file__).resolve().parents[2] / 'docs/sale_corrections_schema.sql').read_text()
        self.connection.execute(correction_migration.replace('BEGIN;', '').replace('COMMIT;', '')
                                .replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        operations_migration = (Path(__file__).resolve().parents[2] / 'docs/reports_adjustments_schema.sql').read_text()
        self.connection.execute(operations_migration.replace('BEGIN;', '').replace('COMMIT;', '')
                                .replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        cash_migration = (Path(__file__).resolve().parents[2] / 'docs/cash_movements_schema.sql').read_text()
        self.connection.execute(cash_migration.replace('BEGIN;', '').replace('COMMIT;', '')
                                .replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        receipt_migration = (Path(__file__).resolve().parents[2] / 'docs/receipt_batches_schema.sql').read_text()
        self.connection.execute(receipt_migration.replace('BEGIN;', '').replace('COMMIT;', ''))
        customer_migration = (Path(__file__).resolve().parents[2] / 'docs/customers_schema.sql').read_text()
        self.connection.execute(customer_migration.replace('BEGIN;', '').replace('COMMIT;', '')
                                .replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        credit_migration = (Path(__file__).resolve().parents[2] / 'docs/credit_schema.sql').read_text()
        self.connection.execute(credit_migration.replace('BEGIN;', '').replace('COMMIT;', '').replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        due_migration = (Path(__file__).resolve().parents[2] / 'docs/credit_due_dates_schema.sql').read_text()
        self.connection.execute(due_migration.replace('BEGIN;', '').replace('COMMIT;', '').replace('CREATE TABLE', 'CREATE TEMP TABLE'))
        barcode_migration = (Path(__file__).resolve().parents[2] / 'docs/product_barcodes_schema.sql').read_text()
        self.connection.execute(barcode_migration.replace('BEGIN;', '').replace('COMMIT;', ''))
        self.connection.execute("INSERT INTO users (username, password_hash, role) VALUES ('tester', 'unused', 'manager')")
        self.connection.commit()

        override = patch.dict(main.app.dependency_overrides, {
            auth.get_current_user: lambda: {"id": 1, "role": "manager", "username": "tester"}
        })
        override.start()
        self.addCleanup(override.stop)

        @contextmanager
        def test_connection():
            yield self.connection

        self.enterContext(patch_workflow_connections(test_connection))
        self.client = TestClient(main.app, raise_server_exceptions=False)

    def rows(self, sql):
        with self.connection.transaction():
            return self.connection.execute(sql).fetchall()

    def snapshot(self):
        return (
            self.rows("SELECT branch_id, product_id, quantity FROM inventory ORDER BY branch_id"),
            self.rows("SELECT branch_id, quantity_change, movement_type, notes FROM stock_movements ORDER BY id"),
        )

    def receipt(self, request_key=None, **changes):
        return self.client.post("/stock-receipts", headers={"Idempotency-Key": request_key or str(uuid.uuid4())}, json={
            "branch_id": 1, "product_id": 1, "quantity": 100, "notes": "Delivery", **changes})

    def dispatch(self, request_key=None, **changes):
        return self.client.post("/stock-transfers", headers={"Idempotency-Key": request_key or str(uuid.uuid4())}, json={
            "source_branch_id": 1, "destination_branch_id": 2,
            "product_id": 1, "quantity": 20, "notes": "Dispatch", **changes})

    def transfer(self, request_key=None, **changes):
        # Existing end-to-end tests complete both dispatch and receiving steps.
        response = self.dispatch(request_key=request_key, **changes)
        if response.status_code == 201:
            confirmation = self.client.post('/stock-transfers/' + str(response.json()['transfer_id']) + '/confirm')
            if confirmation.status_code != 200:
                return confirmation
            response = TestResponse(status_code=201, json={**response.json(), **confirmation.json()})
        return response

    def fail_movements(self, movement_type):
        # Test-only constraint forces an actual PostgreSQL insert failure.
        with self.connection.transaction():
            self.connection.execute(
                "ALTER TABLE pg_temp.stock_movements ADD CHECK (movement_type <> '" + movement_type + "')")

    def test_receipt_existing_inventory(self):
        response = self.receipt()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["updated_quantity"], 150)
        self.assertEqual(self.snapshot(), ([(1, 1, 150)], [(1, 100, "stock_received", "Delivery")]))

    def test_receipt_retry_returns_original_response_after_later_changes(self):
        key = str(uuid.uuid4())
        first = self.receipt(request_key=key)
        self.assertEqual(first.status_code, 201)
        self.receipt(quantity=10)
        before = self.snapshot()
        retry = self.receipt(request_key=key)
        self.assertEqual(retry.status_code, 201)
        self.assertEqual(retry.json(), first.json())
        self.assertEqual(self.snapshot(), before)

    def test_transfer_retry_does_not_move_stock_twice(self):
        key = str(uuid.uuid4())
        first = self.transfer(request_key=key)
        self.assertEqual(first.status_code, 201)
        before = self.snapshot()
        self.assertEqual(self.transfer(request_key=key).json(), first.json())
        self.assertEqual(self.snapshot(), before)

    def test_key_reuse_with_different_payload_or_endpoint_is_conflict(self):
        key = str(uuid.uuid4())
        self.assertEqual(self.receipt(request_key=key).status_code, 201)
        before = self.snapshot()
        for changes in (dict(quantity=1), dict(notes="Changed"), dict(branch_id=2)):
            self.assertEqual(self.receipt(request_key=key, **changes).status_code, 409)
        self.assertEqual(self.transfer(request_key=key).status_code, 409)
        self.assertEqual(self.snapshot(), before)

    def test_replay_still_works_after_product_deactivated(self):
        key = str(uuid.uuid4())
        first = self.receipt(request_key=key)
        with self.connection.transaction():
            self.connection.execute("UPDATE products SET is_active = FALSE WHERE id = 1")
        self.assertEqual(self.receipt(request_key=key).json(), first.json())

    def test_failed_movement_releases_key_for_retry(self):
        key = str(uuid.uuid4())
        self.fail_movements("stock_received")
        self.assertEqual(self.receipt(request_key=key).status_code, 500)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM stock_requests"), [(0,)])
        with self.connection.transaction():
            self.connection.execute("ALTER TABLE stock_movements DROP CONSTRAINT stock_movements_movement_type_check")
        self.assertEqual(self.receipt(request_key=key).status_code, 201)
        self.assertEqual(self.snapshot()[0], [(1, 1, 150)])

    def test_response_save_failure_rolls_back_stock_movements_and_key(self):
        key = str(uuid.uuid4())
        with self.connection.transaction():
            # Force the final response UPDATE to fail after stock and movement writes.
            self.connection.execute("ALTER TABLE stock_requests ADD CHECK (response IS NULL)")
        before = self.snapshot()
        self.assertEqual(self.receipt(request_key=key).status_code, 500)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM stock_requests"), [(0,)])

    def test_failed_transfer_can_retry_same_key_after_stock_arrives(self):
        key = str(uuid.uuid4())
        self.assertEqual(self.transfer(request_key=key, quantity=60).status_code, 409)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM stock_requests"), [(0,)])
        self.assertEqual(self.receipt(quantity=10).status_code, 201)
        self.assertEqual(self.transfer(request_key=key, quantity=60).status_code, 201)
        self.assertEqual(self.snapshot()[0], [(1, 1, 0), (2, 1, 60)])

    def test_movement_history_filters_order_and_pagination(self):
        self.assertEqual(self.client.get("/stock-movements").json(), [])
        self.assertEqual(self.receipt().status_code, 201)
        self.assertEqual(self.transfer().status_code, 201)
        rows = self.client.get("/stock-movements").json()
        self.assertEqual([row["movement_type"] for row in rows],
                         ["transfer_in", "transfer_out", "stock_received"])
        self.assertTrue(all(row["created_at"] for row in rows))
        self.assertEqual(self.client.get("/stock-movements?branch_id=2&product_id=1").json(), rows[:1])
        self.assertEqual(self.client.get("/stock-movements?limit=1&offset=1").json(), rows[1:2])
        self.assertEqual(self.client.get("/stock-movements?product_id=99").json(), [])
        self.assertEqual(self.client.get("/stock-movements?offset=100").json(), [])

    def test_movement_history_timestamp_ties_use_id(self):
        self.receipt()
        self.transfer()
        with self.connection.transaction():
            self.connection.execute("UPDATE stock_movements SET created_at = '2026-01-01T00:00:00Z'")
        rows = self.client.get("/stock-movements").json()
        self.assertEqual([row["id"] for row in rows], sorted((row["id"] for row in rows), reverse=True))

    def test_receipt_creates_inventory(self):
        self.assertEqual(self.receipt(branch_id=2).status_code, 201)
        self.assertEqual(self.snapshot()[0], [(1, 1, 50), (2, 1, 100)])

    def test_receipt_missing_and_inactive(self):
        before = self.snapshot()
        for changes, status in ((dict(branch_id=99), 404), (dict(product_id=99), 404),
                                (dict(product_id=2), 409)):
            self.assertEqual(self.receipt(**changes).status_code, status)
            self.assertEqual(self.snapshot(), before)

    def test_receipt_movement_failure_rolls_back(self):
        self.fail_movements("stock_received")
        before = self.snapshot()
        self.assertEqual(self.receipt().status_code, 500)
        self.assertEqual(self.snapshot(), before)

    def test_receipt_overflow_rolls_back(self):
        before = self.snapshot()
        self.assertEqual(self.receipt(quantity=2147483647).status_code, 409)
        self.assertEqual(self.snapshot(), before)

    def test_transfer_creates_destination_and_preserves_total(self):
        response = self.transfer()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["source_quantity"], 30)
        self.assertEqual(response.json()["destination_quantity"], 20)
        self.assertEqual(self.snapshot(), (
            [(1, 1, 30), (2, 1, 20)],
            [(1, -20, "transfer_out", "Dispatch"), (2, 20, "transfer_in", "Dispatch")]))
        transfer_id = self.rows('SELECT id FROM stock_transfers')[0][0]
        self.assertEqual(self.rows('SELECT transfer_id FROM stock_movements ORDER BY id'),
                         [(transfer_id,), (transfer_id,)])

    def test_transfer_existing_destination_and_exact_balance(self):
        self.assertEqual(self.receipt(branch_id=2, quantity=5).status_code, 201)
        self.assertEqual(self.transfer(quantity=50).status_code, 201)
        self.assertEqual(self.snapshot()[0], [(1, 1, 0), (2, 1, 55)])

    def test_transfer_rejections_do_not_change_stock(self):
        before = self.snapshot()
        for changes, status in ((dict(quantity=51), 409), (dict(source_branch_id=2, destination_branch_id=1), 409),
                                (dict(source_branch_id=99), 404), (dict(destination_branch_id=99), 404),
                                (dict(product_id=99), 404), (dict(product_id=2), 409)):
            self.assertEqual(self.transfer(**changes).status_code, status)
            self.assertEqual(self.snapshot(), before)

    def test_failed_confirmation_keeps_dispatched_stock_in_transit(self):
        self.fail_movements("transfer_in")
        before = self.snapshot()
        self.assertEqual(self.transfer().status_code, 500)
        self.assertEqual(self.snapshot(), ([(1, 1, 30)], [(1, -20, "transfer_out", "Dispatch")]))
        self.assertEqual(self.rows("SELECT status FROM stock_transfers"), [("in_transit",)])
        with self.connection.transaction():
            self.connection.execute('ALTER TABLE stock_movements DROP CONSTRAINT stock_movements_movement_type_check')
        transfer_id = self.rows('SELECT id FROM stock_transfers')[0][0]
        self.assertEqual(self.client.post('/stock-transfers/' + str(transfer_id) + '/confirm').status_code, 200)
        self.assertEqual(self.snapshot()[0], [(1, 1, 30), (2, 1, 20)])

    def test_failed_dispatch_rolls_back_stock_transfer_and_request_key(self):
        self.fail_movements('transfer_out')
        before = self.snapshot()
        self.assertEqual(self.dispatch().status_code, 500)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM stock_transfers'), [(0,)])
        self.assertEqual(self.rows('SELECT COUNT(*) FROM stock_requests'), [(0,)])

    def test_transfer_destination_overflow_keeps_stock_in_transit(self):
        self.assertEqual(self.receipt(branch_id=2, quantity=2147483647).status_code, 201)
        before = self.snapshot()
        self.assertEqual(self.transfer().status_code, 409)
        self.assertEqual(self.snapshot()[0], [(1, 1, 30), (2, 1, 2147483647)])
        self.assertEqual(self.rows("SELECT status FROM stock_transfers"), [("in_transit",)])


@unittest.skipUnless(
    os.getenv("RUN_POSTGRES_TESTS") == "1" and os.getenv("RUN_POSTGRES_CONCURRENCY") == "1",
    "Concurrency tests require an isolated test database with CREATE privilege"
)
class ConcurrentStockTests(unittest.TestCase):
    """Separate connections require shared tables in a uniquely named test schema."""

    def setUp(self):
        fixture = PostgresStockTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.connection = fixture.connection
        self.schema = "inventory_test_" + uuid.uuid4().hex
        with self.connection.transaction():
            self.connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.remove_test_schema)
        with self.connection.transaction():
            for table in ("branches", "products", "inventory", "stock_movements", "stock_requests", "users", "user_sessions", "login_attempts", "stock_transfers", "sales", "daily_reconciliations", "sale_orders", "sale_corrections", "sale_correction_items", "discrepancy_events", "stock_adjustments", "cash_movement_requests", "cash_movements", "customers", "customer_changes", "credit_repayments", "credit_due_dates", "credit_due_date_changes"):
                self.connection.execute(sql.SQL(
                    "CREATE TABLE {}.{} (LIKE pg_temp.{} INCLUDING ALL)"
                ).format(sql.Identifier(self.schema), sql.Identifier(table), sql.Identifier(table)))
            self.connection.execute(sql.SQL("INSERT INTO {}.branches (id) VALUES (1), (2)").format(sql.Identifier(self.schema)))
            self.connection.execute(sql.SQL("INSERT INTO {}.products (id, is_active) VALUES (1, TRUE), (2, FALSE)").format(sql.Identifier(self.schema)))
            self.connection.execute(sql.SQL("INSERT INTO {}.users (username, password_hash, role) VALUES ('tester', 'unused', 'manager')").format(sql.Identifier(self.schema)))
            self.connection.execute(sql.SQL(
                "INSERT INTO {}.inventory (branch_id, product_id, quantity) VALUES (1, 1, 50)"
            ).format(sql.Identifier(self.schema)))

    def remove_test_schema(self):
        # Only the UUID-named schema created by this test is ever dropped.
        assert self.schema.startswith("inventory_test_") and len(self.schema) == 47
        self.connection.rollback()
        with self.connection.transaction():
            self.connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def parallel(self, operations):
        barrier = Barrier(len(operations))

        @contextmanager
        def worker_connection():
            with database.get_connection() as connection:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
                connection.execute("SET statement_timeout TO '10s'")
                connection.commit()
                yield connection

        def request(operation):
            route, body, *key = operation
            with TestClient(main.app, raise_server_exceptions=False) as client:
                barrier.wait(timeout=10)
                response = client.post(route, json=body,
                                       headers={"Idempotency-Key": key[0] if key else str(uuid.uuid4())})
                if route == '/stock-transfers' and response.status_code == 201:
                    confirmed = client.post('/stock-transfers/' + str(response.json()['transfer_id']) + '/confirm')
                    if confirmed.status_code != 200:
                        return confirmed.status_code
                return response.status_code

        with patch_workflow_connections(worker_connection):
            with ThreadPoolExecutor(max_workers=len(operations)) as executor:
                return list(executor.map(request, operations))

    def balances(self):
        with self.connection.transaction():
            return self.connection.execute(sql.SQL(
                "SELECT branch_id, quantity FROM {}.inventory ORDER BY branch_id"
            ).format(sql.Identifier(self.schema))).fetchall()

    def movement_count(self):
        with self.connection.transaction():
            return self.connection.execute(sql.SQL(
                "SELECT COUNT(*) FROM {}.stock_movements"
            ).format(sql.Identifier(self.schema))).fetchone()[0]

    def test_simultaneous_receipts_do_not_lose_increments(self):
        operation = ("/stock-receipts", dict(branch_id=2, product_id=1, quantity=10))
        self.assertEqual(self.parallel([operation] * 4), [201] * 4)
        self.assertEqual(self.balances(), [(1, 50), (2, 40)])
        self.assertEqual(self.movement_count(), 4)

    def test_retired_cash_routes_cannot_post_concurrently(self):
        operation=('/cash-movements',dict(branch_id=1,kind='expense',amount='10',reason='Retired'))
        self.assertEqual(self.parallel([operation]*2),[404,404])
        with self.connection.transaction():
            self.assertEqual(self.connection.execute(sql.SQL('SELECT count(*) FROM {}.cash_movements').format(sql.Identifier(self.schema))).fetchone()[0],0)

    def test_customer_edits_cannot_overwrite_each_other(self):
        self.assertEqual(self.parallel([('/customers', {'branch_id':1,'name':'Original farm'})]), [201])
        with self.connection.transaction():
            customer_id = self.connection.execute(sql.SQL('SELECT id FROM {}.customers').format(sql.Identifier(self.schema))).fetchone()[0]
        path = f'/customers/{customer_id}/update'
        body = {'name':'Updated farm','is_active':True,'expected_version':1}
        self.assertEqual(sorted(self.parallel([(path,body),(path,{**body,'name':'Competing edit'})])), [200,409])
        with self.connection.transaction():
            self.assertEqual(self.connection.execute(sql.SQL('SELECT version FROM {}.customers').format(sql.Identifier(self.schema))).fetchone()[0], 2)
            self.assertEqual(self.connection.execute(sql.SQL('SELECT count(*) FROM {}.customer_changes').format(sql.Identifier(self.schema))).fetchone()[0], 2)

    def test_competing_credit_repayments_cannot_overpay(self):
        with self.connection.transaction():
            self.connection.execute(sql.SQL('UPDATE {}.products SET selling_price=100 WHERE id=1').format(sql.Identifier(self.schema)))
        self.assertEqual(self.parallel([('/customers',{'branch_id':1,'name':'Credit farm'})]),[201])
        with self.connection.transaction():
            customer_id=self.connection.execute(sql.SQL('SELECT id FROM {}.customers').format(sql.Identifier(self.schema))).fetchone()[0]
        sale={'branch_id':1,'items':[{'product_id':1,'quantity':1}],'payment_method':'credit','customer_id':customer_id}
        self.assertEqual(self.parallel([('/checkouts',sale)]),[201])
        with self.connection.transaction():
            order_id=self.connection.execute(sql.SQL('SELECT id FROM {}.sale_orders').format(sql.Identifier(self.schema))).fetchone()[0]
        body={'order_id':order_id,'amount':'60','payment_method':'cash'}
        self.assertEqual(sorted(self.parallel([('/credit-repayments',body)]*2)),[201,409])

    def set_sale_price(self):
        with self.connection.transaction():
            self.connection.execute(sql.SQL('UPDATE {}.products SET selling_price = 100, max_discount_percent = 10 WHERE id = 1').format(sql.Identifier(self.schema)))

    def test_competing_sales_cannot_oversell(self):
        self.set_sale_price()
        operation = ('/sales', dict(branch_id=1, product_id=1, quantity=40, payment_method='cash'))
        self.assertEqual(sorted(self.parallel([operation] * 2)), [201, 409])
        self.assertEqual(self.balances(), [(1, 10)])
        self.assertEqual(self.movement_count(), 1)

    def checkout_stock(self):
        with self.connection.transaction():
            self.connection.execute(sql.SQL('UPDATE {}.products SET is_active = TRUE, selling_price = 100, max_discount_percent = 10').format(sql.Identifier(self.schema)))
            self.connection.execute(sql.SQL('INSERT INTO {}.inventory (branch_id, product_id, quantity) VALUES (1, 2, 10)').format(sql.Identifier(self.schema)))

    def test_competing_checkouts_cannot_partially_consume_a_cart(self):
        self.checkout_stock()
        operation = ('/checkouts', dict(branch_id=1, payment_method='cash',
            items=[dict(product_id=1, quantity=40), dict(product_id=2, quantity=6)]))
        self.assertEqual(sorted(self.parallel([operation] * 2)), [201, 409])
        self.assertEqual(self.movement_count(), 2)
        with self.connection.transaction():
            balances = self.connection.execute(sql.SQL('SELECT product_id, quantity FROM {}.inventory ORDER BY product_id').format(sql.Identifier(self.schema))).fetchall()
        self.assertEqual(balances, [(1, 10), (2, 4)])

    def test_duplicate_checkouts_commit_one_purchase(self):
        self.checkout_stock()
        operation = ('/checkouts', dict(branch_id=1, payment_method='pos',
            items=[dict(product_id=1, quantity=2), dict(product_id=2, quantity=3)]), str(uuid.uuid4()))
        self.assertEqual(self.parallel([operation] * 2), [201, 201])
        self.assertEqual(self.movement_count(), 2)
        with self.connection.transaction():
            count = self.connection.execute(sql.SQL('SELECT COUNT(*) FROM {}.sale_orders').format(sql.Identifier(self.schema))).fetchone()[0]
        self.assertEqual(count, 1)

    def test_competing_returns_cannot_refund_the_same_quantity_twice(self):
        self.checkout_stock()
        checkout = ('/checkouts', dict(branch_id=1, payment_method='pos',
            items=[dict(product_id=1, quantity=2), dict(product_id=2, quantity=3)]))
        self.assertEqual(self.parallel([checkout]), [201])
        with self.connection.transaction():
            sale_id = self.connection.execute(sql.SQL('SELECT id FROM {}.sales WHERE product_id = 1').format(sql.Identifier(self.schema))).fetchone()[0]
        operation = ('/sale-corrections', dict(receipt_type='checkout', receipt_id=1, kind='return',
            reason='Unopened goods returned', items=[dict(sale_id=sale_id, quantity=2, restock=True)]))
        self.assertEqual(sorted(self.parallel([operation] * 2)), [201, 409])
        self.assertEqual(self.movement_count(), 3)

    def test_duplicate_voids_restore_stock_once(self):
        self.checkout_stock()
        self.assertEqual(self.parallel([('/checkouts', dict(branch_id=1, payment_method='cash',
            items=[dict(product_id=1, quantity=2), dict(product_id=2, quantity=3)]))]), [201])
        operation = ('/sale-corrections', dict(receipt_type='checkout', receipt_id=1, kind='void',
            reason='Sale entered incorrectly'), str(uuid.uuid4()))
        self.assertEqual(self.parallel([operation] * 2), [201, 201])
        self.assertEqual(self.movement_count(), 4)
        with self.connection.transaction():
            count = self.connection.execute(sql.SQL('SELECT COUNT(*) FROM {}.sale_corrections').format(sql.Identifier(self.schema))).fetchone()[0]
        self.assertEqual(count, 1)

    def test_duplicate_adjustments_change_stock_once(self):
        operation = ('/stock-adjustments', dict(branch_id=1, product_id=1, mode='damage',
            expected_quantity=50, quantity_change=-2, reason='Confirmed broken bags'), str(uuid.uuid4()))
        self.assertEqual(self.parallel([operation] * 2), [201, 201])
        self.assertEqual(self.balances(), [(1, 48)])
        self.assertEqual(self.movement_count(), 1)

    def test_count_adjustment_cannot_overwrite_a_concurrent_sale(self):
        self.set_sale_price()
        operations = [('/sales', dict(branch_id=1, product_id=1, quantity=1, payment_method='cash')),
            ('/stock-adjustments', dict(branch_id=1, product_id=1, mode='physical_count', expected_quantity=50,
                counted_quantity=40, reason='Physical stock count'))]
        statuses = sorted(self.parallel(operations))
        self.assertIn(statuses, ([201, 201], [201, 409]))
        self.assertEqual(self.balances(), [(1, 39 if statuses == [201,201] else 49)])

    def test_concurrent_resolutions_record_one_final_decision(self):
        today = datetime.now(ZoneInfo('Africa/Lagos')).date()
        with self.connection.transaction():
            record = self.connection.execute(sql.SQL('''INSERT INTO {}.daily_reconciliations
                (branch_id,business_date,revision,expected_cash,expected_pos,actual_cash,actual_pos,
                 sales_count,submitted_by,reviewed_by,reviewed_at)
                VALUES (1,%s,1,0,0,-1,0,0,1,1,NOW()) RETURNING id''').format(sql.Identifier(self.schema)), (today,)).fetchone()[0]
        operation = (f'/reconciliations/{record}/discrepancy-events', dict(action='resolve',
            explanation='Investigation completed', resolution_action='Accepted documented difference', responsible_user_id=1))
        self.assertEqual(sorted(self.parallel([operation] * 2)), [201, 409])

    def test_duplicate_simultaneous_sales_apply_once(self):
        self.set_sale_price()
        operation = ('/sales', dict(branch_id=1, product_id=1, quantity=40, payment_method='cash'), str(uuid.uuid4()))
        self.assertEqual(self.parallel([operation] * 2), [201, 201])
        self.assertEqual(self.balances(), [(1, 10)])
        self.assertEqual(self.movement_count(), 1)

    def test_duplicate_simultaneous_reconciliations_create_one_snapshot(self):
        operation = ('/reconciliations', dict(branch_id=1,
            business_date=datetime.now(ZoneInfo('Africa/Lagos')).date().isoformat(),
            actual_cash='0', actual_pos='0'), str(uuid.uuid4()))
        self.assertEqual(self.parallel([operation] * 2), [201, 201])
        with self.connection.transaction():
            count = self.connection.execute(sql.SQL('SELECT COUNT(*) FROM {}.daily_reconciliations').format(sql.Identifier(self.schema))).fetchone()[0]
        self.assertEqual(count, 1)

    def test_parallel_reconciliations_allocate_distinct_revisions(self):
        operation = ('/reconciliations', dict(branch_id=1,
            business_date=datetime.now(ZoneInfo('Africa/Lagos')).date().isoformat(),
            actual_cash='0', actual_pos='0'))
        self.assertEqual(self.parallel([operation] * 2), [201, 201])
        with self.connection.transaction():
            revisions = self.connection.execute(sql.SQL('SELECT revision FROM {}.daily_reconciliations ORDER BY revision').format(sql.Identifier(self.schema))).fetchall()
        self.assertEqual(revisions, [(1,), (2,)])

    def test_sale_and_transfer_compete_for_the_same_stock(self):
        self.set_sale_price()
        operations = [('/sales', dict(branch_id=1, product_id=1, quantity=40, payment_method='cash')),
                      ('/stock-transfers', dict(source_branch_id=1, destination_branch_id=2, product_id=1, quantity=40))]
        self.assertEqual(sorted(self.parallel(operations)), [201, 409])
        with self.connection.transaction():
            total = self.connection.execute(sql.SQL(
                'SELECT (SELECT SUM(quantity) FROM {}.inventory) + (SELECT COALESCE(SUM(quantity), 0) FROM {}.sales)'
            ).format(sql.Identifier(self.schema), sql.Identifier(self.schema))).fetchone()[0]
        self.assertEqual(total, 50)

    def test_simultaneous_admin_demotions_leave_one_active_admin(self):
        with self.connection.transaction():
            self.connection.execute(sql.SQL("UPDATE {}.users SET role = 'admin' WHERE id = 1").format(sql.Identifier(self.schema)))
            self.connection.execute(sql.SQL("INSERT INTO {}.users (username, password_hash, role) VALUES ('second', 'unused', 'admin')").format(sql.Identifier(self.schema)))
        barrier = Barrier(2)

        @contextmanager
        def worker_connection():
            with database.get_connection() as connection:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
                connection.execute("SET statement_timeout TO '10s'")
                connection.commit()
                barrier.wait(timeout=10)
                yield connection

        def demote(user_id):
            try:
                accounts.update_account(accounts.AccountUpdate(role="manager"), user_id, {"id": user_id})
                return 200
            except HTTPException as error:
                return error.status_code

        with patch.object(accounts, "db_connection", worker_connection):
            with ThreadPoolExecutor(max_workers=2) as executor:
                self.assertEqual(sorted(executor.map(demote, (1, 2))), [200, 409])
        with self.connection.transaction():
            remaining = self.connection.execute(sql.SQL("SELECT COUNT(*) FROM {}.users WHERE role = 'admin' AND is_active = TRUE").format(sql.Identifier(self.schema))).fetchone()[0]
        self.assertEqual(remaining, 1)

    def test_simultaneous_login_failures_share_the_limit(self):
        barrier = Barrier(6)

        @contextmanager
        def worker_connection():
            with database.get_connection() as connection:
                connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
                connection.execute("SET statement_timeout TO '10s'")
                connection.commit()
                barrier.wait(timeout=10)
                yield connection

        def failed_login(_):
            try:
                auth.login(auth.LoginRequest(username="unknown", password="wrong password"), Response())
                return 200
            except HTTPException as error:
                return error.status_code

        with patch.object(auth, "db_connection", worker_connection):
            with ThreadPoolExecutor(max_workers=6) as executor:
                self.assertEqual(sorted(executor.map(failed_login, range(6))), [401] * 5 + [429])
        with self.connection.transaction():
            failures = self.connection.execute(sql.SQL("SELECT failures FROM {}.login_attempts WHERE username = 'unknown'").format(sql.Identifier(self.schema))).fetchone()[0]
        self.assertEqual(failures, 5)

    def test_competing_transfers_cannot_oversell(self):
        operation = ("/stock-transfers", dict(source_branch_id=1, destination_branch_id=2,
                                             product_id=1, quantity=40))
        self.assertEqual(sorted(self.parallel([operation] * 2)), [201, 409])
        self.assertEqual(self.balances(), [(1, 10), (2, 40)])
        self.assertEqual(self.movement_count(), 2)

    def test_simultaneous_duplicate_receipts_apply_once(self):
        operation = ("/stock-receipts", dict(branch_id=2, product_id=1, quantity=10), str(uuid.uuid4()))
        self.assertEqual(self.parallel([operation] * 4), [201] * 4)
        self.assertEqual(self.balances(), [(1, 50), (2, 10)])
        self.assertEqual(self.movement_count(), 1)

    def test_simultaneous_duplicate_transfers_apply_once(self):
        operation = ("/stock-transfers", dict(source_branch_id=1, destination_branch_id=2,
                                             product_id=1, quantity=40), str(uuid.uuid4()))
        self.assertEqual(self.parallel([operation] * 2), [201, 201])
        self.assertEqual(self.balances(), [(1, 10), (2, 40)])
        self.assertEqual(self.movement_count(), 2)

    def test_simultaneous_conflicting_key_has_one_winner(self):
        key = str(uuid.uuid4())
        operations = [("/stock-receipts", dict(branch_id=2, product_id=1, quantity=n), key)
                      for n in (10, 20)]
        self.assertEqual(sorted(self.parallel(operations)), [201, 409])
        self.assertIn(self.balances(), ([(1, 50), (2, 10)], [(1, 50), (2, 20)]))
        self.assertEqual(self.movement_count(), 1)

    def test_opposite_transfers_and_receipt_preserve_stock(self):
        with self.connection.transaction():
            self.connection.execute(sql.SQL(
                "INSERT INTO {}.inventory (branch_id, product_id, quantity) VALUES (2, 1, 50)"
            ).format(sql.Identifier(self.schema)))
        operations = [
            ("/stock-transfers", dict(source_branch_id=1, destination_branch_id=2, product_id=1, quantity=10)),
            ("/stock-transfers", dict(source_branch_id=2, destination_branch_id=1, product_id=1, quantity=20)),
            ("/stock-receipts", dict(branch_id=1, product_id=1, quantity=5)),
        ]
        self.assertEqual(self.parallel(operations), [201, 201, 201])
        self.assertEqual(self.balances(), [(1, 65), (2, 40)])
        self.assertEqual(self.movement_count(), 5)


if __name__ == "__main__":
    unittest.main()
