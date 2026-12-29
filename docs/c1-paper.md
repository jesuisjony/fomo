# Move C1 paper polling to Railway

After merge, Cat creates a separate `c1-paper` cron service in the production
environment of `fomo-collector`. Leave the collector and its volume alone.

1. Connect `jesuisjony/fomo` on `main`. Set `RAILWAY_DOCKERFILE_PATH=Dockerfile.c1-paper`
   on the new service. Keep the image command `python c1_paper.py --once`.
   Leave the schedule disabled during migration.
2. Mount a dedicated persistent volume at `/data`. Keep the image defaults
   `FOMO_C1_DIR=/data` and `FOMO_C1_REQUIRE_STATE=1`. The lock and temporary
   state file share this directory. The guard prevents a fresh start.
3. Set the private variable `FOMO_C1_ROSTER_JSON` to the original JSON array
   or set `FOMO_C1_ROSTER=/data/roster.json` and transfer the file privately.
   Choose one source. Preserve all 47 entries and their order.
4. Stop the box loop after a completed poll. Wait for pending quote checks
   to finish. Back up `state.json` and `ledger.jsonl` together. Copy both
   files privately to the volume root. Compare checksums with the originals.
   Keep the box stopped while Railway owns the record.
5. Set the cron schedule to `3 * * * *` for hourly polls at minute three UTC.
   Check for a successful exit and a new heartbeat. Compare its hour with
   `last_hour` in state and check the ledger for gaps or duplicate hours.
   A repeat poll in the same hour skips the hourly decision.
6. If migration fails, disable the schedule and wait for the job to exit.
   Inspect both files before restarting. If Railway advanced the record,
   copy the matching pair back before resuming the box loop. Never run both.
