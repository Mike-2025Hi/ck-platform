# Backup operations (R-23)

## Scope

- **Git repo** (`~/Projects/ck-platform`): commit + push to remote daily.
- **SSD data** (`$CK_SSD_ROOT`): Time Machine or rsync snapshot weekly.

## rsync example

```bash
rsync -a --delete \
  /Volumes/OWC4T/ck-platform-data/ \
  /Volumes/BACKUP/ck-platform-data-$(date +%Y%m%d)/
```

## Restore checklist

1. Mount SSD and verify `warehouse/manifest.json`.
2. Restore `runtime/` from backup or regenerate via `ck-data ingest`.
3. Run `bash scripts/ci.sh` before resuming research.
