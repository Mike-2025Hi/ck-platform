# Data backfill

Historical warehouse fills use the same Writer + DataCleaner path as nightly ingest.

## Daily domain

```bash
cd ~/Projects/ck-platform
export CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data
export CK_LOCAL_ROOT=runtime

.venv/bin/ck-data backfill \
  --source baostock \
  --domain daily \
  --start 2020-01-01 \
  --end 2024-12-31 \
  --symbols 600519.SH 000001.SZ
```

Or pass a symbol list file:

```bash
.venv/bin/ck-data backfill \
  --source baostock \
  --domain daily \
  --start 2020-01-01 \
  --end 2024-12-31 \
  --symbols-file config/watchlist.txt
```

## Outputs

| Path | Purpose |
|------|---------|
| `${SSD}/warehouse/daily/` | Cleaned daily bars |
| `${SSD}/warehouse/manifest.json` | Append-only ingest/backfill record (R-01) |
| `runtime/backfill/manifest.json` | Latest backfill id |
| `runtime/ingest/quality_report.json` | L1 quality summary |

## Rules

- Writes always go through `DataCleaner` before parquet.
- Switching primary source requires an explicit `--source` on backfill; domains are not auto-merged across sources.
- Web does not trigger backfill in Phase 1; use CLI or documented Cursor skill only.
