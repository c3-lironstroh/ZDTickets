# [Shell / CVREL] ZD #37234 - Model output chart fails: Failed to read cold normalized data files

## TL;DR
Model output charts (and sometimes sensor correlation jobs) fail when `PointPhysicalMeasurementSeries#fetchNormalizedData` cannot read cold normalized NTS files. Root cause is a platform bug fixed in **c3server 8.8.12+362** (also **8.7.17+408** and **8.9**). Until the env is upgraded, support remediates affected series with `PointPhysicalMeasurementSeries.refreshNormalization` (`force: true`) in the datalake app on node pool `ntscomp`.

## Applicability
- **Customer(s):** Any (first documented on Shell CVREL; pattern is platform-wide)
- **Application(s):** Any app that reads cold normalized `PointPhysicalMeasurementSeries` data (e.g. Reliability / CVREL Model Operations charts, sensor correlation / association jobs)
- **Versions affected:** c3server builds **before** 8.8.12+362 (and before 8.7.17+408 on 8.7). Shell CVREL was on **8.8.9+262** when this was hit.
- **Environment:** Any env using NTS cold storage for physical measurement series (prod / non-prod)

## Symptoms
- On **Alert Detail → Models → Model Operations**, the **Model output chart** does not load for one or more tags / sensors.
- Browser console / network shows HTTP **500** from chart data APIs (e.g. `ModelPredictionChartHelper#getChartData`).
- Underlying error text includes:  
  `Failed to read cold normalized data files for series id <seriesId>`  
  raised from `PointPhysicalMeasurementSeries#fetchNormalizedData`.
- Related failures may appear on **sensor correlation / ReliabilityRisk_SensorAssociation** workflows with the same cold-normalized-data error, even when raw tag data looks current.
- **Example tickets:** ZD #37234 (2026-07-14, Shell CVREL — tags `PLTF3:31FC016.OP`, `HV5:005FC022.OP`; chart + follow-on correlation failures)

## Root cause
Platform defect in reading **cold normalized** time-series files for some `PointPhysicalMeasurementSeries` ids. Tracked as **EXC-36630** (*Failed to read cold normalized data files for series id - XXX*). Engineering confirmed the permanent fix landed in **8.8.12+362** (earliest 8.7 with the fix: **8.7.17+408**; also present in **8.9**). No deeper public RCA was published beyond that platform fix.

## Diagnostic checklist
1. Reproduce on **Alert Detail → Models → Model Operations** (or the failing correlation job) for a reported tag / `srcId`.
2. Confirm the error string **Failed to read cold normalized data files for series id** appears in the API response, server logs, or job failure output.
3. Confirm the cluster **c3server** version is **below** 8.8.12+362 (or below 8.7.17+408 if on 8.7).
4. Optionally list other affected sensors via Splunk:  
   `Failed to read cold normalized data files AND srcType=Sensor | dedup srcId | table srcId`
5. All of the above must hold for this article’s workaround / upgrade path to apply.

## Resolution
### Permanent fix
1. Upgrade the environment to **c3server 8.8.12+362 or later** (or **8.7.17+408+** on 8.7 / **8.9+** as applicable).
2. After upgrade, re-check previously failing Model Operations charts / correlation jobs; residual bad series may still need a one-time `refreshNormalization` (see workaround).

### Workaround
**WORKAROUND** — until the env is on a fixed c3server build. Support can run this.

1. Open the env’s **datalake** app console (Shell example: **shelldatalake**).
2. Run on type `PointPhysicalMeasurementSeries` (use the affected tag / series ids):

```javascript
ids = ['PLTF3:31FC016.OP', 'HV5:005FC022.OP']
PointPhysicalMeasurementSeries.refreshNormalization({
  ids: ids,
  batchSize: 1,
  sync: false,
  force: true,
  nodePool: "ntscomp"
})
```

3. Discover additional impacted sensors (Splunk), then refresh those ids the same way.
4. Re-verify the Model output chart and any failed correlation jobs for those tags.

### Risk / side effects
- `force: true` re-normalizes the listed series; run on identified failing ids only, with `batchSize: 1`, on node pool **`ntscomp`**.
- Async (`sync: false`) — allow time for jobs to finish before declaring fixed.
- Does not replace the platform upgrade; new series can still hit the bug on unfixed builds.

## Escalation path
- **First responder:** Support / FDE (diagnose error string, version, apply refreshNormalization workaround)
- **Engineering owner:** Platform (EXC-36630 / cold NTS normalization); CoE for customer-specific follow-up (Shell: CoE / Reliability)
- **Product owner:** N/A for this platform defect
- **SLA:** Follow normal ticket priority; workaround is available without waiting for upgrade

## Differential
- Chart empty with **no** cold-normalized-data error → different data / UI issue; do not use this article.
- Correlation job failures with a **different** error string → treat as a separate RCA.
- Post-upgrade resource / routing issues → different class of problem (not cold NTS read).

## Related articles
_None at creation time._

## Sources
- Zendesk: [#37234](https://c3energy.zendesk.com/agent/tickets/37234)
- Jira: [SHEL-5847](https://c3energy.atlassian.net/browse/SHEL-5847), [EXC-36630](https://c3energy.atlassian.net/browse/EXC-36630)
- Teams: Shell Platform / Customer issues — Pasquale Andriani (fix in 8.8.12; refreshNormalization workaround; Splunk query); Thomas Jarosz on EXC-36630 (8.8.12+362 / 8.7.17+408)

## Revision history
| Date | Author | Change |
|---|---|---|
| 2026-07-24 | Liron Stroh | Created |
