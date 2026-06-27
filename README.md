# Options Tracker 1.8.1 Bugfix

Bugfix release after the 1.8 block-sequence migration.

## Fixes

- Owned Share delete now deletes by `account + security + block`, not only `block_id`.
- Owned Share delete leaves historical Trades intact and does not require a foreign key.
- `/api/latest-block` is now read-only. It no longer creates `block_sequence` rows or takes `FOR UPDATE` locks during form field changes.
- Adds a defensive SQL cleanup/grant script.

## Deploy

From the extracted `options-tracker` folder:

```bash
cd /srv/Code/options-tracker
sudo systemctl stop options-tracker
sudo cp -a app/. /opt/options-tracker/app/
sudo cp -a sql/. /opt/options-tracker/sql/
sudo cp -a VERSION README.md /opt/options-tracker/
sudo systemctl start options-tracker
```

Run the bugfix SQL:

```bash
sudo -u postgres psql -d options_tracker -f /opt/options-tracker/sql/003_1_8_1_bugfix.sql
```

Restart once more:

```bash
sudo systemctl restart options-tracker
```

Verify:

```bash
cat /opt/options-tracker/VERSION
grep -n "def api_latest_block\|def delete_owned_share" /opt/options-tracker/app/app.py
```
