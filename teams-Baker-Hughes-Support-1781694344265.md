# BH C3 release 3.3 ZD tickets

**Team / channel:** Baker Hughes Support / General
**Source:** https://teams.microsoft.com/l/message/19:NTO7wdI5K8OQQQMRrR9dzMObS9CaelkDtYmYQtYn6bU1@thread.tacv2/1781694344265?tenantId=53ad779a-93e7-485c-ba20-ac8290d7252b&groupId=635cbf06-dfe4-4fd2-a61e-82a26f50516e&parentMessageId=1781694344265&teamName=Baker%20Hughes%20Support&channelName=General&createdTime=1781694344265
**Fetched:** 2026-07-14 10:57 BST

## Parent message

- **From:** Liron Stroh
- **When:** 2026-06-17 12:05 BST
- **Web:** https://teams.microsoft.com/l/message/19%3ANTO7wdI5K8OQQQMRrR9dzMObS9CaelkDtYmYQtYn6bU1%40thread.tacv2/1781694344265?groupId=635cbf06-dfe4-4fd2-a61e-82a26f50516e&tenantId=53ad779a-93e7-485c-ba20-ac8290d7252b&createdTime=1781694344265&parentMessageId=1781694344265

Hi Alex, JR, Saloni,

BH created today 13 16 tickets related to BH C3 release 3.3. Some of them are Urgent/high. When I asked BH why these tickets are urgent in the UAT application, they wrote that I should sync with you.

Can you please clarify the priority of the tickets?

Urgent tickets are usually for Prod outage issues.

We will share the list of tickets here, reproduce them, and create SO tickets.

Please let us know if you have any questions or concerns.

 

Gus FYI

## Replies (15)

### Reply 1 — Liron Stroh @ 2026-06-17 12:41 BST

List of tickets:

[Defect] Item Details: On edit POL we have 'Recommended Supplier Price' and 'Target Unit Price ($) (optional)' fields - Urgent[Defect] Alert - Savings Alerts: Edit Approved or Reject alert - populate values from actioned alert - High[Defect] Items Purchase Requisition: Actioned by, Test target supplier and Target Supplier Country fields are empty when PR is accepted  - Urgent[Defect] Savings Alerts: When alert is triggered by item details purchase requisition buyer name column is empty. - Urgent[Defect] Alerts page Savings tab - Round values in 'Estimated Savings' column on alerts page to 2 decimal values. - High[Defect] Alerts page savings tab - Export accepted alerts - Assignee value is blank in excel file. - Urgent[Defect] Alerts page Savings tab - Export grid has -1 values for fields that are empty into the grid -  - Urgent[Defect] Rules Creation: Add option all for alert category in rule creation. - Urgent[Defect] Edit Approved or Reject alert - populate values from actioned alert - UrgentShould not be able to action closed POL. Could base app guide to why this is possible? - HighClarification on AI vs Human Savings and Best Savings Opportunity Display Logic - HighRollback Issue – Savings Not Reset on Rejection and Not Restored on Reactivation - UrgentAlert Description Mismatch Between Alerts and Item Details (REQ vs PR) - NormalUFW Rule Application to Sourcing Rules and Target Supplier Field Behaviour - HighClarification on “Go Back to Active” Behaviour for Savings Rejection on POL, PReq, SR - High[Defect] Item Details & Supplier Details : Rebates tab is not visible  - High

### Reply 2 — Meena Srinivasan @ 2026-06-17 14:01 BST

JR Diaz Stransky: Can you give us context?

### Reply 3 — JR Diaz Stransky @ 2026-06-17 15:55 BST

Thanks Liron, Please for the UAT tickets make sure Deyan and Nikhil are providing reproducibility steps, BH Priority and minimum required info. We'll pass them through directly to CoE and Product but we need to ensure they're providing sufficient information to collaborate internally within C3.

### Reply 4 — JR Diaz Stransky @ 2026-06-17 15:58 BST

Here's Bug Template BH was provided: https://outlook.office.com/mail/deeplink/attachment/AAkALgAAAAAAHYQDEapmEc2byACqAC%2fEWg0AHyq0lh8jR…

 

If there's an opportunity to automate in ZenDesk it would be most welcome.

### Reply 5 — JR Diaz Stransky @ 2026-06-18 00:01 BST

Meena, For UAT tickets of GA'd Application with sample of Production data, please capture submitted priority (e.g. Urgent - P0, High - P1, ...) in the ZenDesk Ticket and downgrade Priority so it doesn't affect Support Team KPIs. 

 

Please make sure BH is providing reproducibility steps, BH Priority and minimum required info. We'll pass them through directly to CoE and Product but we need to ensure they're providing sufficient information to collaborate internally within C3.

 

Here's Bug Template BH was provided: https://outlook.office.com/mail/deeplink/attachment/AAkALgAAAAAAHYQDEapmEc2byACqAC%2fEWg0AHyq0lh8jR…

### Reply 6 — Liron Stroh @ 2026-06-18 14:40 BST

Hi JR,

How should we report the issues? Should we create an SO ticket or a BHSO ticket? Should we set the parent? Who should we tag in the ticket to make sure someone is working on it?Usually, UAT tickets are Low/Normal priority. What is the expected timeline for all 18 tickets?

### Reply 7 — Liron Stroh @ 2026-07-08 11:14 BST

Hi JR, Saloni,

For these three tickets, BH hasn't provided screenshots.

I asked BH to provide them, but no response in the last week.

Should I create BHSO tickets anyway, or close them?

https://c3energy.zendesk.com/agent/tickets/37118

https://c3energy.zendesk.com/agent/tickets/37129

https://c3energy.zendesk.com/agent/tickets/37130

### Reply 8 — JR Diaz Stransky @ 2026-07-08 19:06 BST

Hey Liron, Thanks for letting me know - the following next time BH's SO team don't reply promptly please tag the following: Nikhil.Holey@bakerhughes.com, Deyan.Stoyanov@bakerhughes.com, charles.mcchesney@BakerHughes.com, Mahnoor.Khan@bakerhughes.com,

 

If Nikhil or Deyan don't respond even after Charlie & Mahnoor are tagged feel free to tag me and sarah.patoli@BakerHughes.com.

 

I've actioned the 3 tickets on you post and will reinforce the process with BH tomorrow during our bi-weekly call.

### Reply 9 — Saloni Khasgiwala @ 2026-07-08 19:33 BST

IO-

 

Internal Backlog for FDE (for Non Prod issues) - https://c3energy.atlassian.net/browse/BHIOAPPDEV-2353

 

SO -

 

Internal Backlog for FDE (for Non Prod issues) - https://c3energy.atlassian.net/browse/BHSO-2130

 

Liron Alex

### Reply 10 — Alex Law @ 2026-07-08 22:46 BST

What should we do for prod issues?

### Reply 11 — Saloni Khasgiwala @ 2026-07-08 22:48 BST

If its Ops related PROD issue I believe you guys create an Ops ticket. For other PROD issues what is the current process ? 

I think everything should have atleast a Jira ticket and then routed to appropiate teams for tracelibility

### Reply 12 — JR Diaz Stransky @ 2026-07-09 21:13 BST
**Attachments:** Feature Request Template.doc, Bug_Template.docx, baker-hughes-uat-ticket-guide.md

Alex, Posting your note and my feedback here so Saloni can chime in:

 

Saloni, Alex put together a guide for BH to submit tickets: baker-hughes-uat-ticket-guide.md

 

 

Below are my notes -  

 

Let's make sure they include: 

1) BH internal tracker ID so we can cross-reference.

2) Tickets Type: Feature Request, Bug, Question, etc...

3) Templates BH CoE aligned on: Bug_Template.docx (reproducibility steps are non-negotiable) and Feature Request Template.doc

4) Note to submitter that that the Jira ticket will be shared prior to closing the ZenDesk so they can add reference to their BH Internal tracker

5) Note that Support will send ticket back if it doesn't include all of the requirements

6) Note that Support will note that if a ticket needs additional info and it's not provided in a timely manner the BH BH Technical Lead, will be CC'd, then the CC BH PM, and then Support will close ticket

Bug_Template.docx

Feature Request Template.doc

### Reply 13 — Saloni Khasgiwala @ 2026-07-09 22:22 BST

(empty message)

### Reply 14 — Liron Stroh @ 2026-07-10 14:46 BST

Saloni, do we have epics for Prod issues?

### Reply 15 — Saloni Khasgiwala @ 2026-07-13 22:50 BST

Liron Alex Tushar Lets create PROD issues here - 

 

SO 3.0

https://c3energy.atlassian.net/browse/BHSO-1390 

 

IO 

https://c3energy.atlassian.net/browse/BHIOAPPDEV-2481

 

Please migrate existing tickets here.
