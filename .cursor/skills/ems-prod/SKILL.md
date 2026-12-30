---
name: ems-prod
description: >-
  SSH to Open EMS production at 65.108.212.26 and inspect or patch the live
  app. Use when the user says prod, production, 220-km.com, 65.108.212.26,
  ssh to the server, or asks to fix the live EMS site.
---

# Open EMS production

Production host, verbatim: `65.108.212.26`.

SSH as root. The local `~/.ssh/config` `Host *` key is already used. Do not print `.env` secrets.

```bash
ssh -o BatchMode=yes -o ConnectTimeout=10 root@65.108.212.26
```

## Layout

| What | Where |
| --- | --- |
| Site | https://220-km.com:9220/ |
| App tree | `/220/open-ems` (deploy tarball, no `.git`) |
| API container | `open-ems-api-1`, code at `/app/app` |
| Web container | `open-ems-web-1` |
| Postgres | `open-ems-db-1`, user/db `openems` |

```bash
docker exec open-ems-db-1 psql -U openems -d openems -c 'SQL'
```

GitHub Actions deploys `main`, `master`, and `preprod` by deleting `/220/open-ems` and rebuilding images. A file copied only into the container writable layer is kept across `docker restart` and lost on the next image rebuild.

## Hotfix

1. Change the file in the local repo and test it.
2. `scp` it to `/tmp` on `65.108.212.26`.
3. Copy to `/220/open-ems/...` and `docker cp` into `open-ems-api-1:/app/...`.
4. `docker restart open-ems-api-1`.
5. Check `docker logs --tail 40 open-ems-api-1` and the public URL.

Huawei FusionSolar login returns failCode 407 (`ACCESS_FREQUENCY_IS_TOO_HIGH`) when logins are too frequent. Do not retry login in a loop. Cached station KPI rows live in `huawei_station_energy_totals`.
