#!/usr/bin/env python3
import os
import sys
from decimal import Decimal
from datetime import datetime, date
from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel
import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))
DATABASE_URL = os.environ['DATABASE_URL']


def cell_date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)):
        return from_excel(v).date()
    if isinstance(v, str) and v.strip():
        return datetime.fromisoformat(v.strip()).date()
    raise ValueError('date is required')


def text(v, default=''):
    if v is None:
        return default
    return str(v).strip()


def dec(v):
    if v is None or v == '':
        return Decimal('0')
    return Decimal(str(v))


def integer(v):
    if v is None or v == '':
        return 0
    return int(v)


def block_id(account, security, block):
    b = integer(block)
    return f'{text(account)}:{text(security).upper()}:{b}' if b > 0 else 'UNASSIGNED'


def rows_after_header(ws):
    for row in ws.iter_rows(min_row=2, values_only=True):
        if all(v is None for v in row):
            continue
        yield row


def import_trades(conn, wb):
    ws = wb['Simplified']
    with conn.cursor() as cur:
        for r in rows_after_header(ws):
            month, week, account, security, opt_type, action, qty, strike, expires, prem_share, premium, block = r[:12]
            cur.execute('''INSERT INTO trades
                (month, week_start, account, security, option_type, action, qty, strike, expires, premium_per_share, premium, block, block_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                (integer(month), cell_date(week), text(account), text(security).upper(), text(opt_type), text(action).upper(), integer(qty), dec(strike), cell_date(expires), dec(prem_share), dec(premium), integer(block), block_id(account, security, block)))


def import_owned_shares(conn, wb):
    ws = wb['OwnedShares']
    with conn.cursor() as cur:
        for r in rows_after_header(ws):
            account, security, invested, current, _total_premium, realized, _net_gain, _roc, block = r[:9]
            if not account or not security or not block:
                continue
            cur.execute('''INSERT INTO owned_shares
                (block_id, account, security, block, invested_capital, current_value, realized_gains)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(block_id) DO UPDATE SET
                  invested_capital=EXCLUDED.invested_capital,
                  current_value=EXCLUDED.current_value,
                  realized_gains=EXCLUDED.realized_gains''',
                (block_id(account, security, block), text(account), text(security).upper(), integer(block), dec(invested), dec(current), dec(realized)))


def seed_block_sequence(conn):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO block_sequence(account, security, next_block)
            SELECT account, security, COALESCE(MAX(block), 0) + 1 AS next_block
            FROM (
                SELECT account, security, block FROM owned_shares WHERE block > 0
                UNION ALL
                SELECT account, security, block FROM trades WHERE block > 0
            ) s
            GROUP BY account, security
            ON CONFLICT (account, security) DO UPDATE
            SET next_block = GREATEST(block_sequence.next_block, EXCLUDED.next_block)''')


def import_performance_notes(conn, wb):
    ws = wb['Performance']
    with conn.cursor() as cur:
        for r in rows_after_header(ws):
            security = text(r[0]).upper()
            if not security or security == '#NAME?':
                continue
            total_premium = dec(r[1])
            notes = text(r[2])
            cur.execute('''INSERT INTO security_performance(security,total_premium,notes)
                           VALUES (%s,%s,%s)
                           ON CONFLICT(security) DO UPDATE SET total_premium=EXCLUDED.total_premium, notes=EXCLUDED.notes''',
                        (security, total_premium, notes))


def import_account_growth(conn, wb):
    ws = wb['Account Growth']
    with conn.cursor() as cur:
        for r in rows_after_header(ws):
            if not r[0]:
                continue
            cur.execute('''INSERT INTO account_growth
                (as_of_date,matt_individual,matt_roth,matt_rollover,nikki_roth,nikki_rollover,hsba,hsa,notes,boy,initial_value,current_adjusted,year_increase,total_increase,percent_increase)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(as_of_date) DO UPDATE SET
                  matt_individual=EXCLUDED.matt_individual, matt_roth=EXCLUDED.matt_roth, matt_rollover=EXCLUDED.matt_rollover,
                  nikki_roth=EXCLUDED.nikki_roth, nikki_rollover=EXCLUDED.nikki_rollover, hsba=EXCLUDED.hsba, hsa=EXCLUDED.hsa,
                  notes=EXCLUDED.notes, boy=EXCLUDED.boy, initial_value=EXCLUDED.initial_value, current_adjusted=EXCLUDED.current_adjusted,
                  year_increase=EXCLUDED.year_increase, total_increase=EXCLUDED.total_increase, percent_increase=EXCLUDED.percent_increase''',
                (cell_date(r[0]), dec(r[1]), dec(r[2]), dec(r[3]), dec(r[4]), dec(r[5]), dec(r[6]), dec(r[7]), text(r[9]), integer(r[11]), dec(r[12]), dec(r[13]), dec(r[14]), dec(r[15]), dec(r[16])))


def import_net_worth(conn, wb):
    ws = wb['NetWorth']
    with conn.cursor() as cur:
        for r in rows_after_header(ws):
            if not r[0]:
                continue
            cur.execute('''INSERT INTO net_worth
                (as_of_date, investments, inprs, esop, house, cars, bank, loan, mortgage, credit_card)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(as_of_date) DO UPDATE SET
                  investments=EXCLUDED.investments, inprs=EXCLUDED.inprs, esop=EXCLUDED.esop, house=EXCLUDED.house,
                  cars=EXCLUDED.cars, bank=EXCLUDED.bank, loan=EXCLUDED.loan, mortgage=EXCLUDED.mortgage, credit_card=EXCLUDED.credit_card''',
                (cell_date(r[0]), dec(r[1]), dec(r[2]), dec(r[3]), dec(r[4]), dec(r[5]), dec(r[6]), dec(r[7]), dec(r[8]), dec(r[9])))


def main():
    if len(sys.argv) != 2:
        print('Usage: import_workbook.py /path/to/OptionTradeLog.xlsx')
        sys.exit(2)
    workbook_path = sys.argv[1]
    wb = load_workbook(workbook_path, data_only=True)
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute('TRUNCATE trades, owned_shares, security_performance, account_growth, net_worth, block_sequence RESTART IDENTITY CASCADE')
        import_trades(conn, wb)
        import_owned_shares(conn, wb)
        import_performance_notes(conn, wb)
        import_account_growth(conn, wb)
        import_net_worth(conn, wb)
        seed_block_sequence(conn)
        conn.commit()
    print('Import complete.')

if __name__ == '__main__':
    main()
