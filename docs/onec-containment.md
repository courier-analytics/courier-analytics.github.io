# 1C containment and controlled session

The attendance bot and scheduled 1C pool/roster collection must remain stopped
following the reported upstream incident. This implementation is **not evidence
that any particular request rate is safe for 1C**. No production restart or test
against 1C is part of installation.

## Install while remaining stopped

Run `tools/install_onec_containment.py` as root after pulling the change. It:

- writes `/etc/courier-onec/policy.json` with access and writes disabled;
- stops/disables attendance, 1C roster, 1C pool collection and the new session service;
- installs a start condition on the old clients without creating its opt-in file;
- terminates identified standalone project 1C probes and their observed descendants;
- reports leftover processes and interrupted/uncertain cases without changing case states;
- installs the session unit with `Restart=no`, and does **not** enable or start it.

The scope is known automation in this repository. This is not a firewall for
arbitrary programs or other machines. If containment reports remaining processes,
do not assume all traffic has stopped. Owners of 1C should also inspect/terminate
old upstream sessions and confirm the incident window against their logs.

## New execution path

Attendance and pool clients submit local requests to a root-only Unix socket.
Only the session service creates a browser. It holds a global process lock for its
entire lifetime and uses the **primary account only**. No second-account browser,
per-courier browser, reconnect, or isolated-browser fallback exists on this path.
The same page and courier list are reused. Each courier's card ID and name must
still match. The card is closed with Escape after read-only verification, never
with an additional Save.

Exact ID searches do not select a DS or first search by name. Search text is filled
once instead of typed character by character. Known filter values are changed
only when required. DOM polling is local and is not counted as HTTP traffic.

All browser HTTP requests, including assets, login and background requests, share
durable rolling minute/day budgets, a per-session budget, minimum request spacing
and an in-flight limit. Task spacing and hourly task budgets are separate. Scheduled
pool reads reuse sufficiently recent verified cache entries. Approved writes always
read live values and retain the existing human approval and no-replay ledger.

HTTP errors, failed lookups, network failures, exceeded budgets, session expiration
or an interrupted client open a persistent circuit. There is no automatic circuit
reset, browser reconnection, or session restart. Unknown saves remain uncertain;
never reset their case states or repeat the save to clear an alert.
Stopping the attendance service also stops the session service through `PartOf`.

## Before any pilot

Obtain the incident time window, source IP/accounts, HTTP request/session counts,
endpoint breakdown, slow operations and permitted connection/query/request limits
from the 1C owners. Browser requests are not equivalent to database query cost.
The owners must approve and observe a small **read-only** pilot. Socket/session
reuse, fill/Enter submission and Escape closing have local tests; they have not
been tested against production 1C after the incident.

The installed policy is intentionally incomplete. No numeric production limits
are guessed. To admit a session, all these values must be explicitly approved:

- `approved_by_owner`, `approval_reference`, timezone-aware `expires_at`;
- `requests_per_minute`, `requests_per_day` (rolling 24 hours), `requests_per_session`;
- `sessions_per_day` (rolling 24 hours), `tasks_per_hour`, `max_inflight`, `session_seconds`;
- `min_request_interval`, `min_task_interval`, `pool_cache_seconds` (seconds).

`writes_enabled` stays false during the pilot. Writes additionally require an
explicit `writes_per_day` budget and the existing per-case group confirmation.
The counters/circuit are private at
`/opt/courier-analytics/private/onec-load/state.json`. Do not delete this file to
get around quotas. Circuit review must preserve counters; changing a policy must
not erase history. There is deliberately no automatic activation command or
installer option that resumes the bot.

When the pilot is approved, launch only the session service manually with its
approved policy and send an explicitly selected read. Do not enable scheduled
clients or create the legacy start marker as part of the pilot. Observe actual
traffic/latency from both sides, especially at login and idle time, before agreeing
to any production rollout. A larger VPS or an additional VPN/account is not an
upstream load-control mechanism.
