# Public-data worker on the existing Civic host

This uses the existing $6/month Civic server, runtime volume and running app
image. It creates no new host, database service or public port. The existing
nightly budget/source timer remains separate. Do not apply it to ASTERI.

`install.sh --enable` requires root, the marked `newark-civic-pulse` host and
the existing `/opt/newark-civic-pulse` path. It installs and verifies the two
systemd units and enables a five-minute timer with up to 20 seconds of jitter.
Provider-specific intervals in `app/civic_live.py` usually cause most checks
to skip. No failed provider is retried continuously or on every visitor request.
These are minimum elapsed intervals; the next five-minute timer tick can add
about five minutes and its small jitter before a due provider actually runs.

Save only an activated Census key, privately and unquoted, in
`/opt/newark-civic-pulse/deploy/civic/.env.live-data`:

```text
CENSUS_API_KEY=ENTER_PRIVATELY
```

The real file must be root-owned, ordinary and mode 0600. Never reuse/copy the
application `.env` as the worker env file. The wrapper permits only the single
Census setting and never passes OpenAI or application signing credentials.

The worker runs nonroot using the running image ID, existing runtime volume,
read-only filesystem, dropped capabilities, no new privileges, 192 MB RAM,
0.35 CPU and no exposed ports. It shares the existing refresh writer lock.
The service has a 270-second deadline and removes only its labeled container on
stop. Data/cache writes are bounded and atomic; no embeddings/models are called.

After installing and checking the timer, set `CIVIC_LIVE_SCHEDULE=enabled` in
the private deployment `.env` and recreate **only the app** to advertise the
schedule. Do not recreate Caddy or change DNS. Inspect without printing secrets:

```sh
systemctl status civic-live-data.timer civic-live-data.service
journalctl -u civic-live-data.service --no-pager -n 60
/opt/newark-civic-pulse/deploy/civic/live-data/run.sh --force
```

The CLI output includes only public provider state and dates. Verify all five
sources through `/api/civic/live`, an actual later timer execution, the existing
briefing/account boundaries and the unchanged proxy/nightly timer. Back up the
four current SQLite files consistently and save source/config/cache privately
before activation; verify a separate restore. Never replace live accounts or
briefing drafts with a local preview database.

Rollback: disable the new timer, restore the saved source/private deployment
configuration, retag the saved previous app image and recreate only the app.
Keep current live SQLite data unless restoring it is explicitly necessary;
this release adds a public JSON cache and uses existing source tables without
a schema migration. Remove the schedule flag when disabling automatic checks.
