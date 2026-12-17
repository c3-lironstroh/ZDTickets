# ZD 37059 - [CV-REL] || INC14976107 || Sensor correlation jobs get failed in C3.AI

**Team / channel:** Shell Platform / Customer issues
**Source:** https://teams.microsoft.com/l/message/19:7f1d28da1ff847609a26f5718d98e2e8@thread.tacv2/1782816114555?tenantId=53ad779a-93e7-485c-ba20-ac8290d7252b&groupId=3c4a8a96-f11a-4cdf-8f54-79da38066963&parentMessageId=1782816114555&teamName=Shell%20Platform&channelName=Customer%20issues&createdTime=1782816114555
**Fetched:** 2026-07-16 15:00 BST

## Parent message

- **From:** Liron Stroh
- **When:** 2026-06-30 11:41 BST
- **Web:** https://teams.microsoft.com/l/message/19%3A7f1d28da1ff847609a26f5718d98e2e8%40thread.tacv2/1782816114555?groupId=3c4a8a96-f11a-4cdf-8f54-79da38066963&tenantId=53ad779a-93e7-485c-ba20-ac8290d7252b&createdTime=1782816114555&parentMessageId=1782816114555
- **Attachments:** image001 (50).png, PSIG unit.docx

Link to the Zendesk ticket

https://c3energy.atlassian.net/browse/SHEL-5843

 

Hi Marco, Ravi, Ebun, Rik, Kesiana,

 

Shell reports a high number of sensor correlation job failures in CV Prod. They've

traced it to a configuration issue — the unit PSIG is not defined in the C3 database:

 

Error invoking Java method Unit#produce: Could not find definition for unit PSIG in

database (c3.platform.typesys.value.unit.UnitUtil.unitNotFound).

 

Failing job IDs: CA:SNA:KFZT9118, CA:SNA:KPT9426, CA:SNA:KP096, CA:SNA:KFZT9006

Workflow ID: ReliabilityRisk_SensorAssociation___50749715-5517-468b-bd80-dc8dbb01cbb9_2a0bddbc-159c-4456-812d-ef8cc3406293

 

Two questions for the CoE:

1. The error references uppercase "PSIG", which isn't in the DB — should Shell be using

   the lowercase unit "psig" instead? Is this a casing issue on their side?

2. Can Shell add the missing units themselves (if so, please share the queries/steps), or

   does this need to be handled by the C3 team?

 

Shell has asked us to prioritize given the volume of failures. Can you please take a look?

## Replies (17)

### Reply 1 — Ravi Khadka @ 2026-07-01 13:29 BST

Rik - this one?

### Reply 2 — Rik van der Kooij @ 2026-07-01 13:41 BST

Looking at the units I agree that the lowercase psig is most likely the correct one. I don't expect it to be related to caching. Just PPMS created in shelldatalake with a Unit that doesn't exist in cvrel.They should be able to. I suggest the following steps to add one:

Check if there is an existing Unit with different upper/lower case letters. If so change the PPMS to use that one. Check if the missing Unit exist in shelldatalake. If so create the Unit in the related app (cvrel in this case) with the information from shelldatalake.Create the missing Unit directly.

### Reply 3 — Ravi Khadka @ 2026-07-01 14:46 BST

Liron- can you check what Rik suggested ?

### Reply 4 — Ravi Khadka @ 2026-07-01 16:04 BST

Liron- you good with this?

### Reply 5 — Liron Stroh @ 2026-07-01 16:06 BST

I will check the data lake and update about the units there

### Reply 6 — Ravi Khadka @ 2026-07-02 09:25 BST

Liron- can you please update? we need to fix this today before 14.00 BST.

### Reply 7 — Liron Stroh @ 2026-07-02 09:36 BST

Yes, I am checking it now.

### Reply 8 — Liron Stroh @ 2026-07-02 09:47 BST
**Attachments:** Screenshot 2026-07-02 at 09.46.44.png

Ravi, Rik, I see the unit PSIG with uppercase in datalake. I will create it in cvrel and ask Shell to rerun the job.

In the datalake, it is defined as below without any UnitComponent.

### Reply 9 — Ravi Khadka @ 2026-07-02 10:07 BST

Please also check this one - part of same ticket

 

Could not find definition for unit MBBL/D in database\

### Reply 10 — Liron Stroh @ 2026-07-02 10:13 BST

Ok. I didn't see that in the ticket. Also cv?

### Reply 11 — Liron Stroh @ 2026-07-02 10:56 BST

Same issue with MBBL/D. I just added it to CV.

### Reply 12 — Ravi Khadka @ 2026-07-02 11:45 BST

Please ask them to run the job again

### Reply 13 — Liron Stroh @ 2026-07-02 11:46 BST

Yes, I have asked in the ticket. Thank you.

### Reply 14 — Liron Stroh @ 2026-07-06 14:15 BST

Hi Rik, Ravi, can Shell add any units they need in datalake/CV/CE?

### Reply 15 — Liron Stroh @ 2026-07-15 10:43 BST

Hi Ravi, Rik, Do you have any updates on this one?

### Reply 16 — Ravi Khadka @ 2026-07-15 10:47 BST

Ebun- Is there a script that we can give to SOM team to add units?

### Reply 17 — Ebun Adebiyi @ 2026-07-15 15:35 BST

Liron Shell can add any units they see fit. Please emphasise when onboarding new Sensors/Assets they should verify the attached units exist in CV.

Another point, rather than asking TAS to rerun, they can do Workflow.Run.forId().recover()
