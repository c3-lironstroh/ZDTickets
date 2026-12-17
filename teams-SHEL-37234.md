# ZD 37234 - [CVREL] : Model output chart is not loading for specified tags

**Team / channel:** Shell Platform / Customer issues
**Source:** https://teams.microsoft.com/l/message/19:7f1d28da1ff847609a26f5718d98e2e8@thread.tacv2/1784039088682?tenantId=53ad779a-93e7-485c-ba20-ac8290d7252b&groupId=3c4a8a96-f11a-4cdf-8f54-79da38066963&parentMessageId=1784039088682&teamName=Shell%20Platform&channelName=Customer%20issues&createdTime=1784039088682
**Fetched:** 2026-07-24 14:49 BST

## Parent message

- **From:** Liron Stroh
- **When:** 2026-07-14 15:24 BST
- **Web:** https://teams.microsoft.com/l/message/19%3A7f1d28da1ff847609a26f5718d98e2e8%40thread.tacv2/1784039088682?groupId=3c4a8a96-f11a-4cdf-8f54-79da38066963&tenantId=53ad779a-93e7-485c-ba20-ac8290d7252b&createdTime=1784039088682&parentMessageId=1784039088682
- **Attachments:** Error 1.txt

Link to the Zendesk ticket

https://c3energy.atlassian.net/browse/SHEL-5847

 

Hi Ravi, Pasquale, Ebun, Rik,

 

Shell reports that the Model output chart is not loading on Alert Detail → Models → Model Operations for two tags: 

PLTF3:31FC016.OP HV5:005FC022.OP
For HV5:005FC022.OP, ModelPredictionChartHelper#getChartData fails with HTTP 500 when fetching chart data — the underlying error is PointPhysicalMeasurementSeries#fetchNormalizedData failing with "Failed to read cold normalized data files for series id 1811910331461220187.41.HV5:005FC022.OP.1" (model id 545b2f74-4352-48a0-8cd9-cd88f446cc8d). 

Shell also suspects other tags may be affected and is asking us to identify any additional impacted models, find the root cause, and implement a fix. 

Can you please take a look?

## Replies (4)

### Reply 1 — Pasquale Andriani @ 2026-07-14 17:31 BST

https://c3energy.atlassian.net/browse/EXC-36630?focusedCommentId=3886384 -> fix landed in 8.8.12 . Workaround is to refreshNormalization with force: true

### Reply 2 — Liron Stroh @ 2026-07-15 12:34 BST

Hi Pasquale, Thank you for the update. Can you please clarify on which type I should run refreshNormalization? Is there any other setting I should use?

### Reply 3 — Pasquale Andriani @ 2026-07-15 13:24 BST

you can do something like 

 

 

ids = ['PLTF3:31FC016.OP', 'HV5:005FC022.OP']
PointPhysicalMeasurementSeries.refreshNormalization({ids: ids, batchSize: 1, sync: false, force: true, nodePool: "ntscomp"})
since on PointPhysicalMeasurementSeries do it in shelldatalake

### Reply 4 — Pasquale Andriani @ 2026-07-15 13:29 BST

to grab other affected Sensor, yout can grab these via Splunk

 

Failed to read cold normalized data files  AND srcType=Sensor | dedup  srcId | table srcId
