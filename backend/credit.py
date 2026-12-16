"""Credit: extracted workflows; URLs and transactions are unchanged."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Header, Path, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from auth import get_current_user, require_stock_manager, scoped_branch
from credit_helpers import credit_totals
from database import db_connection
from receipt_helpers import ORDER_COLUMNS, order_response
from stock_requests import begin_stock_request, finish_stock_request

# Group related endpoints without changing their existing paths.
router = APIRouter(tags=['Credit'])


class CreditRepaymentCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    order_id: int = Field(strict=True, gt=0, le=2147483647)
    amount: Decimal = Field(gt=0, max_digits=24, decimal_places=2)
    payment_method: Literal['cash', 'pos']
    notes: str | None = Field(default=None, max_length=1000)


class RepaymentVoid(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator('reason')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('A reversal reason is required')
        return value.strip()


REPAYMENT_COLUMNS = 'id, order_id, branch_id, amount, payment_method, notes, reversal_of, created_by, recorded_by_name, created_at'


def repayment_response(row):
    result = dict(zip(REPAYMENT_COLUMNS.split(', '), row))
    result['amount'] = format(result['amount'], '.2f')
    result['created_at'] = result['created_at'].isoformat()
    result['receipt_number'] = f"FAS-P-{result['id']:08d}"
    if len(row) > 10:
        result.update(customer_name=row[10], branch_name=row[11])
    return result


# Calculate debt once per invoice. Separate aggregates avoid counting payments
# twice when an invoice also has more than one correction.
CREDIT_BALANCES = """WITH balances AS (
 SELECT o.*, COALESCE(p.paid,0) AS repaid, COALESCE(c.reduced,0) AS debt_reduced,
 o.total_amount-COALESCE(p.paid,0)-COALESCE(c.reduced,0) AS outstanding,
 p.last_payment_at, d.due_date, COALESCE(d.version,0) AS due_version,
 (d.due_date < (CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Lagos')::date
  AND o.total_amount-COALESCE(p.paid,0)-COALESCE(c.reduced,0)>0) IS TRUE AS is_overdue
 FROM sale_orders o
 LEFT JOIN (SELECT order_id,SUM(amount) AS paid,
 MAX(created_at) FILTER (WHERE amount>0) AS last_payment_at FROM credit_repayments GROUP BY order_id) p ON p.order_id=o.id
 LEFT JOIN (SELECT order_id,SUM(debt_reduction) AS reduced FROM sale_corrections GROUP BY order_id) c ON c.order_id=o.id
 LEFT JOIN credit_due_dates d ON d.order_id=o.id
 WHERE o.payment_method='credit' AND (%s::integer IS NULL OR o.branch_id=%s)
) """


@router.get('/credit-sales')
def credit_sales(branch_id: int | None = Query(default=None, gt=0, le=2147483647),
                 customer_id: int | None = Query(default=None, gt=0, le=2147483647),
                 unpaid_only: bool = False,
                 limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
                 user: dict = Depends(get_current_user)):
    branch_id = scoped_branch(user, branch_id)
    with db_connection() as connection:
        rows = connection.execute(CREDIT_BALANCES + f"""SELECT {ORDER_COLUMNS},
            repaid,debt_reduced,due_date,due_version,is_overdue FROM balances
            WHERE (%s::integer IS NULL OR customer_id=%s) AND (NOT %s OR outstanding>0)
            ORDER BY due_date ASC NULLS LAST,id DESC LIMIT %s OFFSET %s""",
            (branch_id,branch_id,customer_id,customer_id,unpaid_only,limit,offset)).fetchall()
    return [{**order_response(row[:12]), 'repaid':format(row[12], '.2f'), 'debt_reduced':format(row[13],'.2f'),
             'outstanding':format(row[6]-row[12]-row[13], '.2f'),
             'due_date':row[14].isoformat() if row[14] else None,
             'due_version':row[15], 'is_overdue':row[16]} for row in rows]


@router.get('/credit-customers')
def credit_customers(branch_id: int | None = Query(default=None, gt=0, le=2147483647),
                     search: str = Query(default='', max_length=150),
                     overdue_only: bool = False,
                     customer_id: int | None = Query(default=None, gt=0, le=2147483647),
                     limit: int = Query(default=20, ge=1, le=100), offset: int = Query(default=0, ge=0),
                     user: dict = Depends(get_current_user)):
    branch_id = scoped_branch(user, branch_id)
    # One statement gives the customer list and alert the same database snapshot.
    with db_connection() as connection:
        row = connection.execute(CREDIT_BALANCES + """, customers_summary AS (
          SELECT c.id,c.name,c.phone,c.branch_id,c.is_active,
          COALESCE(SUM(b.total_amount),0)::text AS original_credit,
          COALESCE(SUM(b.repaid),0)::text AS repaid,
          COALESCE(SUM(b.debt_reduced),0)::text AS debt_reduced,
          COALESCE(SUM(b.outstanding),0)::text AS outstanding,
          MAX(b.last_payment_at) AS last_payment_at,
          COUNT(b.id) FILTER (WHERE b.outstanding>0) AS unpaid_invoices,
          COUNT(b.id) FILTER (WHERE b.is_overdue) AS overdue_invoices
          FROM customers c LEFT JOIN balances b ON b.customer_id=c.id
          WHERE (%s::integer IS NULL OR c.branch_id=%s)
          GROUP BY c.id
        ), page AS (SELECT * FROM customers_summary
          WHERE (strpos(lower(name),lower(%s))>0 OR strpos(COALESCE(phone,''),%s)>0)
          AND (%s::integer IS NULL OR id=%s) AND (NOT %s OR overdue_invoices>0)
          ORDER BY (outstanding::numeric>0) DESC,lower(name),id LIMIT %s OFFSET %s)
        SELECT COALESCE((SELECT jsonb_agg(to_jsonb(page)) FROM page),'[]'::jsonb),
          (SELECT COUNT(*) FROM balances WHERE is_overdue),
          COALESCE((SELECT SUM(outstanding) FROM balances WHERE is_overdue),0),
          (CURRENT_TIMESTAMP AT TIME ZONE 'Africa/Lagos')::date
        """, (branch_id,branch_id,branch_id,branch_id,search,search,customer_id,customer_id,overdue_only,limit,offset)).fetchone()
    return dict(customers=row[0], overdue_invoices=row[1], overdue_amount=format(row[2],'.2f'), today=row[3].isoformat())


class CreditDueDate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    due_date: date
    expected_version: int = Field(strict=True, ge=0, le=2147483647)


@router.post('/credit-sales/{order_id}/due-date')
def set_due_date(request: CreditDueDate, order_id: int = Path(gt=0, le=2147483647),
                 user: dict = Depends(require_stock_manager)):
    with db_connection() as connection:
        with connection.transaction():
            row = connection.execute("SELECT branch_id FROM sale_orders WHERE id=%s AND payment_method='credit'", (order_id,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail='Credit invoice not found')
            # Match the lock order used by repayments and sale corrections.
            connection.execute('SELECT id FROM branches WHERE id=%s FOR UPDATE', (row[0],))
            connection.execute('SELECT id FROM sale_orders WHERE id=%s FOR UPDATE', (order_id,))
            old = connection.execute('SELECT due_date,version FROM credit_due_dates WHERE order_id=%s', (order_id,)).fetchone()
            version = old[1] if old else 0
            if version != request.expected_version:
                # A lost response can be retried without creating a second audit entry.
                if old and version == request.expected_version+1 and old[0] == request.due_date:
                    return dict(order_id=order_id,due_date=old[0].isoformat(),due_version=version)
                raise HTTPException(status_code=409, detail='Due date changed. Refresh before editing again.')
            connection.execute("""INSERT INTO credit_due_dates (order_id,due_date,updated_by)
              VALUES (%s,%s,%s) ON CONFLICT (order_id) DO UPDATE SET due_date=EXCLUDED.due_date,
              updated_by=EXCLUDED.updated_by,version=credit_due_dates.version+1,updated_at=clock_timestamp()""",
              (order_id,request.due_date,user['id']))
            connection.execute('INSERT INTO credit_due_date_changes (order_id,old_due_date,due_date,changed_by) VALUES (%s,%s,%s,%s)',
                               (order_id,old[0] if old else None,request.due_date,user['id']))
    return dict(order_id=order_id,due_date=request.due_date.isoformat(),due_version=version+1)


@router.get('/credit-repayments')
def repayments(branch_id: int | None = Query(default=None, gt=0, le=2147483647),
               order_id: int | None = Query(default=None, gt=0, le=2147483647),
               limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
               user: dict = Depends(get_current_user)):
    branch_id = scoped_branch(user, branch_id)
    with db_connection() as connection:
        columns = ', '.join('p.'+key for key in REPAYMENT_COLUMNS.split(', '))
        rows = connection.execute(f'''SELECT {columns}, o.customer_name, o.branch_name
            FROM credit_repayments p JOIN sale_orders o ON o.id=p.order_id
            WHERE (%s::integer IS NULL OR p.branch_id = %s) AND (%s::integer IS NULL OR p.order_id = %s)
            ORDER BY p.id DESC LIMIT %s OFFSET %s;''', (branch_id, branch_id, order_id, order_id, limit, offset)).fetchall()
    return [repayment_response(row) for row in rows]


@router.get('/customers/{customer_id}/balance')
def customer_balance(customer_id: int = Path(gt=0, le=2147483647), user: dict = Depends(get_current_user)):
    with db_connection() as connection:
        row = connection.execute('''SELECT c.branch_id, c.name,
            COALESCE((SELECT SUM(total_amount
                - COALESCE((SELECT SUM(amount) FROM credit_repayments p WHERE p.order_id=o.id),0)
                - COALESCE((SELECT SUM(debt_reduction) FROM sale_corrections s WHERE s.order_id=o.id),0))
                FROM sale_orders o WHERE customer_id=c.id AND payment_method='credit'),0)
            FROM customers c WHERE c.id=%s;''', (customer_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail='Customer not found')
    scoped_branch(user, row[0])
    return dict(customer_id=customer_id, branch_id=row[0], name=row[1], outstanding=format(row[2],'.2f'),
                generated_at=datetime.now(ZoneInfo('Africa/Lagos')).isoformat())


@router.post('/credit-repayments', status_code=201)
def repay_credit(request: CreditRepaymentCreate, idempotency_key: UUID = Header(),
                 user: dict = Depends(get_current_user)):
    payload = request.model_dump(mode='json'); payload['amount'] = format(request.amount, '.2f')
    with db_connection() as connection:
        with connection.transaction():
            with connection.cursor() as cursor:
                cursor.execute("SELECT branch_id FROM sale_orders WHERE id = %s AND payment_method = 'credit';", (request.order_id,))
                row = cursor.fetchone()
                if row is None:
                    raise HTTPException(status_code=404, detail='Credit sale not found')
                branch_id = row[0]
                # Re-check scope even for a retry after an account's branch changes.
                scoped_branch(user, branch_id)
                previous = begin_stock_request(cursor, idempotency_key, 'credit_repayment', payload, user['id'])
                if previous is not None:
                    return previous
                # Same lock order as sale corrections/counts: branch, then receipt.
                cursor.execute('SELECT id FROM branches WHERE id = %s FOR UPDATE;', (branch_id,))
                cursor.execute('SELECT id FROM sale_orders WHERE id = %s FOR UPDATE;', (request.order_id,))
                if request.amount > Decimal(credit_totals(cursor, request.order_id)['outstanding']):
                    raise HTTPException(status_code=409, detail='Repayment exceeds the outstanding debt')
                cursor.execute(f'''INSERT INTO credit_repayments (order_id, branch_id, amount, payment_method,
                    notes, created_by, recorded_by_name) VALUES (%s,%s,%s,%s,%s,%s,
                    (SELECT username FROM users WHERE id = %s)) RETURNING {REPAYMENT_COLUMNS};''',
                    (request.order_id, branch_id, request.amount, request.payment_method, request.notes, user['id'], user['id']))
                result = repayment_response(cursor.fetchone())
                result.update(credit_totals(cursor, request.order_id))
                finish_stock_request(cursor, idempotency_key, result)
    return result


@router.post('/credit-repayments/{repayment_id}/void', status_code=201)
def void_repayment(request: RepaymentVoid, repayment_id: int = Path(gt=0, le=2147483647),
                   idempotency_key: UUID = Header(), user: dict = Depends(require_stock_manager)):
    with db_connection() as connection:
        with connection.transaction():
            with connection.cursor() as cursor:
                previous = begin_stock_request(cursor, idempotency_key, 'repayment_void',
                    {'repayment_id':repayment_id, **request.model_dump()}, user['id'])
                if previous is not None:
                    return previous
                cursor.execute(f'SELECT {REPAYMENT_COLUMNS} FROM credit_repayments WHERE id = %s;', (repayment_id,))
                row = cursor.fetchone()
                if row is None:
                    raise HTTPException(status_code=404, detail='Repayment not found')
                original = repayment_response(row)
                cursor.execute('SELECT id FROM branches WHERE id = %s FOR UPDATE;', (original['branch_id'],))
                cursor.execute('SELECT id FROM sale_orders WHERE id = %s FOR UPDATE;', (original['order_id'],))
                cursor.execute('SELECT id FROM credit_repayments WHERE reversal_of = %s;', (repayment_id,))
                if row[3] <= 0 or cursor.fetchone() is not None:
                    raise HTTPException(status_code=409, detail='Repayment is already reversed or is itself a reversal')
                totals = credit_totals(cursor, original['order_id'])
                if Decimal(totals['outstanding']) + row[3] > Decimal(totals['credit_net_total']):
                    raise HTTPException(status_code=409, detail='Cannot reverse collections already used for a customer refund')
                # Append a signed reversal dated today; original receipt stays intact.
                cursor.execute(f'''INSERT INTO credit_repayments (order_id, branch_id, amount, payment_method,
                    notes, reversal_of, created_by, recorded_by_name) VALUES (%s,%s,%s,%s,%s,%s,%s,
                    (SELECT username FROM users WHERE id = %s)) RETURNING {REPAYMENT_COLUMNS};''',
                    (row[1],row[2],-row[3],row[4],request.reason,repayment_id,user['id'],user['id']))
                result = repayment_response(cursor.fetchone())
                result.update(credit_totals(cursor, original['order_id']))
                finish_stock_request(cursor, idempotency_key, result)
    return result
