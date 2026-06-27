import os
import math
from decimal import Decimal, ROUND_HALF_EVEN, InvalidOperation
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))
DATABASE_URL = os.environ['DATABASE_URL']

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'dev-only-change-me')

MONEY_QUANT = Decimal('0.01')


def db():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def rows(sql, params=None):
    with db() as conn, conn.cursor() as cur:
        cur.execute(sql, params or {})
        return cur.fetchall()


def scalar(sql, params=None):
    with db() as conn, conn.cursor() as cur:
        cur.execute(sql, params or {})
        result = cur.fetchone()
        if not result:
            return 0
        return list(result.values())[0]


def execute(sql, params=None):
    with db() as conn, conn.cursor() as cur:
        cur.execute(sql, params or {})
        conn.commit()


def num(v):
    if v in (None, ''):
        return Decimal('0')
    return Decimal(str(v).replace(',', '').strip())


def money(value):
    if value in (None, ''):
        value = Decimal('0')
    try:
        amount = Decimal(str(value)).quantize(MONEY_QUANT, rounding=ROUND_HALF_EVEN)
    except (InvalidOperation, ValueError):
        return value
    sign = '-' if amount < 0 else ''
    amount = abs(amount)
    return f"{sign}${amount:,.2f}"


def pct(value):
    if value in (None, ''):
        return '0.00%'
    try:
        amount = Decimal(str(value)).quantize(MONEY_QUANT, rounding=ROUND_HALF_EVEN)
    except (InvalidOperation, ValueError):
        return value
    return f"{amount:,.2f}%"


app.jinja_env.filters['money'] = money
app.jinja_env.filters['pct'] = pct


def build_trade_exact_filter(q):
    if not q:
        return '', {}
    clauses = [
        'account = %(q)s',
        'security = %(q_upper)s',
        'action = %(q_upper)s',
        'option_type = %(q)s',
        'block_id = %(q)s',
    ]
    params = {'q': q, 'q_upper': q.upper()}
    if q.isdigit():
        clauses.append('month = %(q_int)s')
        clauses.append('trade_id = %(q_int)s')
        clauses.append('block = %(q_int)s')
        params['q_int'] = int(q)
    if len(q) == 10 and q[4] == '-' and q[7] == '-':
        clauses.append('week_start = %(q_date)s')
        clauses.append('expires = %(q_date)s')
        params['q_date'] = q
    return 'WHERE (' + ' OR '.join(clauses) + ')', params


def build_owned_exact_filter(q):
    if not q:
        return '', {}
    clauses = ['account = %(q)s', 'security = %(q_upper)s', 'block_id = %(q)s']
    params = {'q': q, 'q_upper': q.upper()}
    if q.isdigit():
        clauses.append('block = %(q_int)s')
        params['q_int'] = int(q)
    return 'WHERE (' + ' OR '.join(clauses) + ')', params


def validate_trade_form(f):
    errors = []
    action = (f.get('action') or '').strip().upper()
    premium = num(f.get('premium'))
    month_text = (f.get('month') or '').strip()

    if not (month_text.isdigit() and len(month_text) == 6):
        errors.append('Month must be YYYYMM, for example 202606.')
    if action == 'BTC' and premium >= 0:
        errors.append('BTC premium must be negative. Example: -210.11')
    if action in ('STO', 'STC') and premium <= 0:
        errors.append(f'{action} premium should be positive.')
    return errors


def validate_owned_share_form(f):
    errors = []
    if not (f.get('account') or '').strip():
        errors.append('Account is required.')
    if not (f.get('security') or '').strip():
        errors.append('Security is required.')
    return errors


def make_block_id(account, security, block):
    return f"{account}:{security}:{block}" if block and int(block) > 0 else 'UNASSIGNED'


def get_or_create_sequence(cur, account, security):
    cur.execute('''
        INSERT INTO block_sequence(account, security, next_block)
        VALUES (%(account)s, %(security)s, 1)
        ON CONFLICT (account, security) DO NOTHING
    ''', {'account': account, 'security': security})
    cur.execute('''
        SELECT next_block
        FROM block_sequence
        WHERE account = %(account)s AND security = %(security)s
        FOR UPDATE
    ''', {'account': account, 'security': security})
    return cur.fetchone()['next_block']


def resolve_trade_block(cur, account, security):
    # Current open share block wins. If no open block exists, use the pending sequence block.
    cur.execute('''
        SELECT block, block_id
        FROM owned_shares
        WHERE account = %(account)s AND security = %(security)s
        ORDER BY block DESC
        LIMIT 1
    ''', {'account': account, 'security': security})
    existing = cur.fetchone()
    if existing:
        return existing['block'], existing['block_id']
    block = get_or_create_sequence(cur, account, security)
    return block, make_block_id(account, security, block)


def allocate_owned_share_block(cur, account, security):
    # Allocate and consume the next block number for a new current/open share block.
    block = get_or_create_sequence(cur, account, security)
    block_id = make_block_id(account, security, block)
    cur.execute('''
        UPDATE block_sequence
        SET next_block = %(next_block)s
        WHERE account = %(account)s AND security = %(security)s
    ''', {'next_block': block + 1, 'account': account, 'security': security})
    return block, block_id


def trade_params_from_form(f, block=None, block_id=None):
    account = f['account'].strip()
    security = f['security'].strip().upper()
    block = int(block or 0)
    return dict(
        month=int(f['month']),
        week_start=f['week_start'],
        account=account,
        security=security,
        option_type=f['option_type'].strip(),
        action=f['action'].strip().upper(),
        qty=int(f.get('qty') or 0),
        strike=num(f.get('strike')),
        expires=f['expires'],
        premium_per_share=num(f.get('premium_per_share')),
        premium=num(f.get('premium')),
        block=block,
        block_id=block_id or make_block_id(account, security, block),
    )


def owned_share_params_from_form(f, block=None, block_id=None):
    account = f['account'].strip()
    security = f['security'].strip().upper()
    return dict(
        block_id=block_id,
        account=account,
        security=security,
        block=int(block or 0),
        invested_capital=num(f.get('invested_capital')),
        current_value=num(f.get('current_value')),
        realized_gains=num(f.get('realized_gains')),
    )


@app.route('/api/latest-block')
def api_latest_block():
    account = request.args.get('account', '').strip()
    security = request.args.get('security', '').strip().upper()
    if not account or not security:
        return jsonify({'block': None, 'block_id': None, 'source': 'missing'})

    # Read-only lookup. This endpoint must not create sequence rows or take row locks.
    # Actual block assignment happens only during the final save transaction.
    with db() as conn, conn.cursor() as cur:
        cur.execute('''
            SELECT block, block_id
            FROM owned_shares
            WHERE account = %(account)s AND security = %(security)s
            ORDER BY block DESC
            LIMIT 1
        ''', {'account': account, 'security': security})
        existing = cur.fetchone()
        if existing:
            return jsonify({'block': existing['block'], 'block_id': existing['block_id'], 'source': 'owned_shares'})

        cur.execute('''
            SELECT next_block
            FROM block_sequence
            WHERE account = %(account)s AND security = %(security)s
        ''', {'account': account, 'security': security})
        seq = cur.fetchone()
        if seq:
            block = seq['next_block']
            return jsonify({'block': block, 'block_id': make_block_id(account, security, block), 'source': 'sequence'})

    return jsonify({'block': None, 'block_id': None, 'source': 'new_on_save'})


@app.route('/')
def dashboard():
    kpis = rows('''
        SELECT
          COALESCE((SELECT SUM(premium) FROM trades), 0)::numeric(14,2) AS lifetime_premium,
          COALESCE((SELECT premium FROM v_monthly_premium ORDER BY month DESC LIMIT 1), 0)::numeric(14,2) AS latest_month_premium,
          COALESCE((SELECT premium FROM v_weekly_revenue ORDER BY week_start DESC LIMIT 1), 0)::numeric(14,2) AS latest_week_premium,
          COALESCE((SELECT COUNT(*) FROM trades), 0) AS trade_count
    ''')[0]
    monthly = rows('SELECT * FROM v_monthly_premium ORDER BY month DESC LIMIT 12')
    weekly = rows('SELECT * FROM v_weekly_revenue ORDER BY week_start DESC LIMIT 12')
    accounts = rows('SELECT * FROM v_account_premium ORDER BY total_premium DESC')
    securities = rows('SELECT * FROM v_security_performance_live ORDER BY total_premium DESC LIMIT 20')
    return render_template('dashboard.html', kpis=kpis, monthly=monthly, weekly=weekly, accounts=accounts, securities=securities)


@app.route('/trades')
def trades():
    q = request.args.get('q', '').strip()
    group_by = request.args.get('group_by', 'none')
    page = max(int(request.args.get('page', 1) or 1), 1)
    per_page = int(request.args.get('per_page', 50) or 50)
    per_page = min(max(per_page, 10), 250)

    allowed_groups = {
        'none': None,
        'month': 'month',
        'account': 'account',
        'security': 'security',
        'action': 'action',
        'option_type': 'option_type',
        'block_id': 'block_id',
    }
    if group_by not in allowed_groups:
        group_by = 'none'

    where_sql, search_params = build_trade_exact_filter(q)
    params = {'limit': per_page, 'offset': (page - 1) * per_page, **search_params}
    group_col = allowed_groups[group_by]
    order_sql = f'{group_col} ASC, week_start DESC, trade_id DESC' if group_col else 'week_start DESC, trade_id DESC'

    total_count = scalar(f'SELECT COUNT(*) AS count FROM trades {where_sql}', params)
    trade_rows = rows(f'''
        SELECT * FROM trades
        {where_sql}
        ORDER BY {order_sql}
        LIMIT %(limit)s OFFSET %(offset)s
    ''', params)

    group_rows = []
    if group_col:
        group_rows = rows(f'''
            SELECT {group_col}::text AS group_value,
                   COUNT(*) AS trade_count,
                   SUM(qty) AS total_qty,
                   SUM(premium)::numeric(14,2) AS total_premium,
                   MIN(week_start) AS first_week,
                   MAX(week_start) AS last_week
            FROM trades
            {where_sql}
            GROUP BY {group_col}
            ORDER BY {group_col}
        ''', params)

    total_pages = max(math.ceil(total_count / per_page), 1)
    return render_template('trades.html', trades=trade_rows, groups=group_rows, q=q, group_by=group_by, page=page, per_page=per_page, total_count=total_count, total_pages=total_pages)


@app.route('/trades/add', methods=['GET','POST'])
def add_trade():
    if request.method == 'POST':
        f = request.form
        errors = validate_trade_form(f)
        if errors:
            for error in errors:
                flash(error, 'error')
            return render_template('trade_form.html', trade=f, mode='add')

        account = f['account'].strip()
        security = f['security'].strip().upper()
        with db() as conn, conn.cursor() as cur:
            block, block_id = resolve_trade_block(cur, account, security)
            params = trade_params_from_form(f, block, block_id)
            cur.execute('''INSERT INTO trades
                (month, week_start, account, security, option_type, action, qty, strike, expires, premium_per_share, premium, block, block_id)
                VALUES (%(month)s,%(week_start)s,%(account)s,%(security)s,%(option_type)s,%(action)s,%(qty)s,%(strike)s,%(expires)s,%(premium_per_share)s,%(premium)s,%(block)s,%(block_id)s)''', params)
            conn.commit()
        return redirect(url_for('trades'))
    return render_template('trade_form.html', trade={}, mode='add')


@app.route('/trades/<int:trade_id>/edit', methods=['GET','POST'])
def edit_trade(trade_id):
    existing = rows('SELECT * FROM trades WHERE trade_id = %(trade_id)s', {'trade_id': trade_id})
    if not existing:
        flash(f'Trade {trade_id} was not found.', 'error')
        return redirect(url_for('trades'))

    if request.method == 'POST':
        f = request.form
        errors = validate_trade_form(f)
        if errors:
            for error in errors:
                flash(error, 'error')
            return render_template('trade_form.html', trade=f, mode='edit', trade_id=trade_id)

        old = existing[0]
        account = f['account'].strip()
        security = f['security'].strip().upper()
        with db() as conn, conn.cursor() as cur:
            if account == old['account'] and security == old['security']:
                block, block_id = old['block'], old['block_id']
            else:
                block, block_id = resolve_trade_block(cur, account, security)
            params = trade_params_from_form(f, block, block_id)
            params['trade_id'] = trade_id
            cur.execute('''UPDATE trades SET
                month = %(month)s,
                week_start = %(week_start)s,
                account = %(account)s,
                security = %(security)s,
                option_type = %(option_type)s,
                action = %(action)s,
                qty = %(qty)s,
                strike = %(strike)s,
                expires = %(expires)s,
                premium_per_share = %(premium_per_share)s,
                premium = %(premium)s,
                block = %(block)s,
                block_id = %(block_id)s
                WHERE trade_id = %(trade_id)s''', params)
            conn.commit()
        flash(f'Trade {trade_id} updated.', 'success')
        return redirect(url_for('trades'))

    return render_template('trade_form.html', trade=existing[0], mode='edit', trade_id=trade_id)


@app.route('/owned-shares')
def owned_shares():
    q = request.args.get('q', '').strip()
    group_by = request.args.get('group_by', 'account')
    page = max(int(request.args.get('page', 1) or 1), 1)
    per_page = int(request.args.get('per_page', 100) or 100)
    per_page = min(max(per_page, 10), 250)

    allowed_groups = {'none': None, 'account': 'account', 'security': 'security'}
    if group_by not in allowed_groups:
        group_by = 'account'

    where_sql, search_params = build_owned_exact_filter(q)
    params = {'limit': per_page, 'offset': (page - 1) * per_page, **search_params}
    group_col = allowed_groups[group_by]
    order_sql = f'{group_col} ASC, security ASC, account ASC, block ASC' if group_col else 'account ASC, security ASC, block ASC'

    total_count = scalar(f'SELECT COUNT(*) AS count FROM owned_shares {where_sql}', params)
    data = rows(f'''
        SELECT * FROM owned_shares
        {where_sql}
        ORDER BY {order_sql}
        LIMIT %(limit)s OFFSET %(offset)s
    ''', params)

    group_rows = []
    if group_col:
        group_rows = rows(f'''
            SELECT {group_col}::text AS group_value,
                   COUNT(*) AS block_count,
                   SUM(invested_capital)::numeric(14,2) AS invested_capital,
                   SUM(current_value)::numeric(14,2) AS current_value,
                   SUM(total_premium)::numeric(14,2) AS total_premium,
                   SUM(realized_gains)::numeric(14,2) AS realized_gains,
                   SUM(net_gain)::numeric(14,2) AS net_gain
            FROM owned_shares
            {where_sql}
            GROUP BY {group_col}
            ORDER BY {group_col}
        ''', params)

    total_pages = max(math.ceil(total_count / per_page), 1)
    return render_template('owned_shares.html', rows=data, groups=group_rows, q=q, group_by=group_by, page=page, per_page=per_page, total_count=total_count, total_pages=total_pages)


@app.route('/owned-shares/add', methods=['GET','POST'])
def add_owned_share():
    if request.method == 'POST':
        f = request.form
        errors = validate_owned_share_form(f)
        if errors:
            for error in errors:
                flash(error, 'error')
            return render_template('owned_share_form.html', row=f, mode='add')

        account = f['account'].strip()
        security = f['security'].strip().upper()
        try:
            with db() as conn, conn.cursor() as cur:
                block, block_id = allocate_owned_share_block(cur, account, security)
                params = owned_share_params_from_form(f, block, block_id)
                cur.execute('''INSERT INTO owned_shares
                    (block_id, account, security, block, invested_capital, current_value, realized_gains)
                    VALUES (%(block_id)s,%(account)s,%(security)s,%(block)s,%(invested_capital)s,%(current_value)s,%(realized_gains)s)''', params)
                conn.commit()
            flash(f'Owned share block {block_id} created.', 'success')
            return redirect(url_for('owned_shares'))
        except Exception as ex:
            flash(f'Owned share block was not saved: {ex}', 'error')
            return render_template('owned_share_form.html', row=f, mode='add')
    return render_template('owned_share_form.html', row={}, mode='add')


@app.route('/owned-shares/<path:block_id>/edit', methods=['GET','POST'])
def edit_owned_share(block_id):
    existing = rows('SELECT * FROM owned_shares WHERE block_id = %(block_id)s', {'block_id': block_id})
    if not existing:
        flash(f'Owned share block {block_id} was not found.', 'error')
        return redirect(url_for('owned_shares'))

    if request.method == 'POST':
        f = request.form
        errors = validate_owned_share_form(f)
        if errors:
            for error in errors:
                flash(error, 'error')
            return render_template('owned_share_form.html', row=f, mode='edit', block_id=block_id)

        old = existing[0]
        params = owned_share_params_from_form(f, old['block'], old['block_id'])
        params['old_block_id'] = block_id
        execute('''UPDATE owned_shares SET
            account = %(account)s,
            security = %(security)s,
            invested_capital = %(invested_capital)s,
            current_value = %(current_value)s,
            realized_gains = %(realized_gains)s
            WHERE block_id = %(old_block_id)s''', params)
        flash('Owned share block updated. Total Premium and Net Gain were recalculated automatically.', 'success')
        return redirect(url_for('owned_shares'))

    return render_template('owned_share_form.html', row=existing[0], mode='edit', block_id=block_id)


@app.route('/owned-shares/delete', methods=['POST'])
def delete_owned_share():
    account = request.form['account'].strip()
    security = request.form['security'].strip().upper()
    block = int(request.form['block'])
    execute('''
        DELETE FROM owned_shares
        WHERE account = %(account)s
          AND security = %(security)s
          AND block = %(block)s
    ''', {'account': account, 'security': security, 'block': block})
    flash('Owned share block deleted. Trade history was left intact.', 'success')
    return redirect(url_for('owned_shares'))


@app.route('/account-growth')
def account_growth():
    data = rows('''SELECT *,
        (matt_individual + matt_roth + matt_rollover + nikki_roth + nikki_rollover + hsba + hsa)::numeric(14,2) AS total
        FROM account_growth ORDER BY as_of_date DESC''')
    return render_template('account_growth.html', rows=data)


@app.route('/net-worth')
def net_worth():
    data = rows('''SELECT *,
        (investments + inprs + esop + house + cars + bank)::numeric(14,2) AS gross,
        (investments + inprs + esop + house + cars + bank + loan + mortgage + credit_card)::numeric(14,2) AS net
        FROM net_worth ORDER BY as_of_date DESC''')
    return render_template('net_worth.html', rows=data)


@app.route('/performance', methods=['GET','POST'])
def performance():
    if request.method == 'POST':
        execute('''INSERT INTO security_performance(security,total_premium,notes)
                   VALUES (%(security)s,0,%(notes)s)
                   ON CONFLICT(security) DO UPDATE SET notes = EXCLUDED.notes''',
                {'security': request.form['security'].upper(), 'notes': request.form.get('notes','')})
        return redirect(url_for('performance'))
    data = rows('SELECT * FROM v_security_performance_live ORDER BY total_premium DESC')
    return render_template('performance.html', rows=data)


if __name__ == '__main__':
    app.run(host=os.environ.get('APP_HOST','127.0.0.1'), port=int(os.environ.get('APP_PORT','8000')), debug=True)
