# Zendesk macros

Pulled: 2026-08-05T14:36:43Z  
Filter: `access=account`  
Total: **24** (7 active, 17 inactive)

| # | ID | Title | Active | Restriction | Actions | Usage 30d |
|---|----|-------|--------|-------------|---------|-----------|
| 1 | 50731132463892 | BH-UAT -Ticket Closure | yes | all agents | 1 | 30 |
| 2 | 6200390871316 | Close and resolve after confirmation | yes | all agents | 3 | 1 |
| 3 | 20570431446292 | Close ticket | yes | all agents | 2 | 12 |
| 4 | 32683681931412 | Known Task | yes | all agents | 2 | 10 |
| 5 | 5900625434900 | New Issue | yes | all agents | 2 | 88 |
| 6 | 39426774197524 | Point user to cluster access | yes | all agents | 2 | 0 |
| 7 | 49419627636244 | Verify closure of Pending issues | yes | all agents | 2 | 0 |
| 8 | 34917841 | Award remaining 400 points and solve the ticket | no | all agents | 2 | 0 |
| 9 | 26894177 | Close and redirect to topics | no | all agents | 6 | 0 |
| 10 | 26894197 | Customer not responding | no | all agents | 2 | 0 |
| 11 | 26894187 | Downgrade and inform | no | all agents | 2 | 0 |
| 12 | 360143853051 | Enel - New deploy request standard fields | no | all agents | 7 | 0 |
| 13 | 360139220331 | Enel - New ticket standard fields | no | all agents | 4 | 0 |
| 14 | 360143853011 | Enel - Pending ticket standard inactivity resolution | no | all agents | 2 | 0 |
| 15 | 1900004617787 | Generic Reply | no | all agents | 1 | 0 |
| 16 | 30742335 | Gift card delay | no | all agents | 6 | 0 |
| 17 | 34758758 | Initial response to missing 400 points question | no | all agents | 1 | 0 |
| 18 | 360219131491 | Other Inquiry | no | all agents | 6 | 0 |
| 19 | 360213804192 | Pending ticket standard inactivity resolution | no | all agents | 2 | 0 |
| 20 | 27484734 | Rewards Redemption Delay | no | all agents | 3 | 0 |
| 21 | 360219009772 | Sales Inquiry | no | all agents | 6 | 0 |
| 22 | 26894147 | Take it! | no | all agents | 3 | 0 |
| 23 | 34913736 | Ways to Save Feature Now Working & Solve Ticket | no | all agents | 3 | 0 |
| 24 | 5900837291668 | Write first reply and take ticket | no | all agents | 3 | 0 |

---

## Definitions

### [50731132463892] BH-UAT -Ticket Closure

- Status: `active`
- Restriction: all agents
- Description: Ticket closure in 24 hours after Jira created.
- Usage: 1h=1, 24h=2, 7d=9, 30d=30
- Created: 2026-06-26T17:44:23Z · Updated: 2026-06-26T17:45:23Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},</p><p>&nbsp;</p><p>This is an issue in UAT. A corresponding Jira ticket has been created. We will go ahead and close this ticket in Zendesk. The COE will reac…

### [6200390871316] Close and resolve after confirmation

- Status: `active`
- Restriction: all agents
- Description: This macro performs the following updates:  1) Adds the standard resolution comment. 2) Sets the ticket status to "Solved".
- Usage: 1h=0, 24h=0, 7d=1, 30d=1
- Created: 2022-05-11T08:48:48Z · Updated: 2025-12-29T18:51:17Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}}, </p><p><br></p><p>Thank you for confirming. I'm marking this ticket as solved.</p>
  - `comment_value` → Hello {{ticket.requester.first_name}}, \n\nThank you for confirming. I'm marking this ticket as solved.\n
  - `status` → solved

### [20570431446292] Close ticket

- Status: `active`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=3, 30d=12
- Created: 2023-11-02T17:20:11Z · Updated: 2025-12-29T18:51:23Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},</p><p><br></p><p>The request has been completed. We will close this ticket. Please feel free to reopen this ticket if there are any further concerns.</p><p><b…
  - `comment_value` → Hello {{ticket.requester.first_name}},\n\nThe request has been completed. We will close this ticket. Please feel free to reopen this ticket if there are any further concerns.\n\n{{current_user.first_name}…

### [32683681931412] Known Task

- Status: `active`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=1, 30d=10
- Created: 2024-12-03T18:47:26Z · Updated: 2025-12-29T18:51:30Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},</p><p>&nbsp;</p><p>We have received your ticket. We will work on this and get back to you as soon as possible.</p><p>&nbsp;</p><p>{{current_user.first_name}}<…
  - `comment_value` → Hello {{ticket.requester.first_name}},\n \nWe have received your ticket. We will work on this and get back to you as soon as possible.\n \n{{current_user.first_name}} \n

### [5900625434900] New Issue

- Status: `active`
- Restriction: all agents
- Usage: 1h=0, 24h=2, 7d=15, 30d=88
- Created: 2022-04-28T08:26:44Z · Updated: 2025-12-29T18:50:19Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},</p><p>&nbsp;</p><p>We have received your ticket. We will investigate this and get back to you as soon as possible.</p><p>&nbsp;</p><p>{{current_user.first_nam…
  - `comment_value` → Hello {{ticket.requester.first_name}},\n \nWe have received your ticket. We will investigate this and get back to you as soon as possible.\n \n{{current_user.first_name}} \n

### [39426774197524] Point user to cluster access

- Status: `active`
- Restriction: all agents
- Description: Point user to cluster access
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2025-07-18T00:08:53Z · Updated: 2025-12-29T18:51:37Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},</p><p>&nbsp;</p><p><span style="background-color:rgb(248,249,249);color:rgb(41,50,57);">Please reach out to StudioAdmins on this cluster or via this form to g…
  - `comment_value` → Hello {{ticket.requester.first_name}},\n \nPlease reach out to StudioAdmins on this cluster or via this form to gain access to this cluster: https://c3energy.atlassian.net/jira/software/projects/CSOL/fo…

### [49419627636244] Verify closure of Pending issues

- Status: `active`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2026-05-19T21:53:25Z · Updated: 2026-05-19T21:53:25Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},</p><p>&nbsp;</p><p>Is this issue resolved? &nbsp;Can we go ahead and close this issue if this is not an issue anymore?</p><p>&nbsp;</p><p>{{current_user.first…
  - `comment_value` → Hello {{ticket.requester.first_name}},\n \nWe have not heard back from you. Is this issue resolved?  Can we go ahead and close this issue if this is not an issue anymore?\n \n{{current_user.first_name}} \n

### [34917841] Award remaining 400 points and solve the ticket

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2013-03-26T17:00:56Z · Updated: 2020-12-16T15:14:07Z
- Actions:
  - `comment_value` → Thank you for signing up to the online energy saver program! We appreciate your participation. \n\nWe have awarded you the remaining 400 points to bring the total award to 500 points.\n\nThank you for you…
  - `status` → solved

### [26894177] Close and redirect to topics

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2012-04-12T17:15:23Z · Updated: 2023-11-02T17:14:05Z
- Actions:
  - `status` → solved
  - `priority` → normal
  - `type` → incident
  - `assignee_id` → current_user
  - `group_id` → current_groups
  - `comment_value` → Thank you for your request. Your issue is well-known and we encourage you to visit our message forums for further guidance.

### [26894197] Customer not responding

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2012-04-12T17:15:23Z · Updated: 2023-11-02T17:14:32Z
- Actions:
  - `status` → pending
  - `comment_value` → {{current_user.name}} has tried to contact {{ticket.requester.name}} without luck.

### [26894187] Downgrade and inform

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2012-04-12T17:15:23Z · Updated: 2023-11-02T17:14:37Z
- Actions:
  - `priority` → low
  - `comment_value` → Our help desk is experiencing unusually high traffic currently, why we regret to inform you that you will experience some delays in us getting back to you.

### [360143853051] Enel - New deploy request standard fields

- Status: `inactive`
- Restriction: all agents
- Description: This macro performs the following updates:  1) Sets the "Assignee" field of the ticket to the current user 2) Adds these agents from the Rome office in "CC": Eleonora, Emanuele, Alberto 3) Sets the "Owner" field to Operations 4) Sets the "Request Type" field to "Deployment" 5) Sets the "Product" field to "C3 AI Suite"
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2020-04-06T09:01:49Z · Updated: 2022-05-05T06:53:50Z
- Actions:
  - `follower` → 2523810666
  - `follower` → 389934704252
  - `custom_fields_360026449391` → operations
  - `assignee_id` → current_user
  - `custom_fields_23841579` → deployment
  - `custom_fields_24363935` → cyberphysix
  - `follower` → 679960719

### [360139220331] Enel - New ticket standard fields

- Status: `inactive`
- Restriction: all agents
- Description: This macro performs the following updates:  1) Sets the "Assignee" field of the ticket to you 2) Adds these agents from the Rome office in "CC": Eleonora, Emanuele. 3) Sets the "Owner" to Support
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2020-02-28T15:36:55Z · Updated: 2022-05-05T06:53:50Z
- Actions:
  - `follower` → 2523810666
  - `follower` → 389934704252
  - `custom_fields_360026449391` → support
  - `assignee_id` → current_user

### [360143853011] Enel - Pending ticket standard inactivity resolution

- Status: `inactive`
- Restriction: all agents
- Description: This macro performs the following updates:  1) Adds the standard resolution comment; 2) Sets the ticket status to "Solved".
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2020-04-06T09:00:30Z · Updated: 2022-05-05T06:53:50Z
- Actions:
  - `comment_value_html` → <p><i>Hello, </i></p><p><i><br></i></p><p><i>We haven't heard from you about this issue so we are marking it as solved. </i></p><p><i><br></i></p><p><i>If you have any follow-up to share within the ne…
  - `status` → solved

### [1900004617787] Generic Reply

- Status: `inactive`
- Restriction: all agents
- Description: Generic Reply
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2021-08-18T06:32:41Z · Updated: 2023-11-02T17:13:42Z
- Actions:
  - `comment_value_html` → <p>Hi {{ticket.requester.first_name}},</p><p><br></p><p>Your request has been received by C3 AI Support.</p><p><br></p><p>Thanks,</p><p>{{current_user.name}}<br></p>

### [30742335] Gift card delay

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2014-06-12T23:52:41Z · Updated: 2020-12-16T15:13:35Z
- Actions:
  - `status` → pending
  - `priority` → 
  - `type` → 
  - `assignee_id` → 347137432
  - `group_id` → 20198267
  - `comment_value` → channel:all | Hello,\n\nThere has been a high influx of gift card requests. You should receive yours within two weeks. We apologize for the delay. I will keep your ticket open and alert you once they go…

### [34758758] Initial response to missing 400 points question

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2013-03-19T17:13:39Z · Updated: 2013-04-02T22:28:22Z
- Actions:
  - `comment_value` → Thank you for signing up for the online energy saver program.\n\nYour additional 400 bonus points will be awarded to your account within the next 7 business days.\n\nThank you for your patience.\n\nPlease l…

### [360219131491] Other Inquiry

- Status: `inactive`
- Restriction: all agents
- Description: Response to other inquiries
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2021-08-16T02:26:00Z · Updated: 2023-11-02T17:14:41Z
- Actions:
  - `status` → solved
  - `priority` → low
  - `custom_fields_23841579` → not_a_defect
  - `custom_fields_24363935` → cyberphysix
  - `assignee_id` → current_user
  - `comment_value_html` → <p>Hi {{ticket.requester.first_name}},</p><p><br></p><p>You have reached out to C3 AI Support. This email address exists to provide technical support to our Customers or Training Partners.<br><br>If y…

### [360213804192] Pending ticket standard inactivity resolution

- Status: `inactive`
- Restriction: all agents
- Description: This macro performs the following updates:   1) Adds the standard resolution comment.  2) Sets the ticket status to "Solved".  Please note that this macro does not apply to Enel because it was agreed that the waiting time until a ticket is moved from Solved to Closed is 14 days instead of the standard 7 that apply to any other customer. Therefore, you should update the comment of this macro before sending the reply on any Enel ticket. 
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2021-07-12T11:42:27Z · Updated: 2023-11-02T17:14:55Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},&nbsp;</p><p><br></p><p>We haven't heard from you about this issue, so we mark it as solved.</p><p><br></p><p>If you have any follow-up to share within the nex…
  - `status` → solved

### [27484734] Rewards Redemption Delay

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2013-07-30T21:18:13Z · Updated: 2020-12-16T15:13:46Z
- Actions:
  - `comment_value` → Thank you for inquiring about your gift card. \n\nRewards redemptions are processed on a weekly basis and can take up to 10 days to receive. We appreciate your patience and thank you for conserving ener…
  - `assignee_id` → 347137432
  - `status` → solved

### [360219009772] Sales Inquiry

- Status: `inactive`
- Restriction: all agents
- Description: Response to sales inquiries
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2021-08-13T01:14:01Z · Updated: 2023-11-02T17:13:32Z
- Actions:
  - `status` → solved
  - `priority` → low
  - `custom_fields_23841579` → not_a_defect
  - `custom_fields_24363935` → cyberphysix
  - `assignee_id` → current_user
  - `comment_value_html` → <p>Hi {{ticket.requester.first_name}},</p><p><br></p><p>You have reached out to C3 AI Support. This email address exists to provide technical support to our Customers or Training Partners.<br><br>If y…

### [26894147] Take it!

- Status: `inactive`
- Restriction: all agents
- Description: Assigns the ticket to the current Group, Agent and provides the requester a first reply.
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2012-04-12T17:15:23Z · Updated: 2023-11-02T17:14:49Z
- Actions:
  - `group_id` → current_groups
  - `assignee_id` → current_user
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},</p><p>Thank you for your request. We are investigating and we will get back to you shortly.</p><p><br></p><p>Thanks,</p><p>{{current_user.first_name}}​&nbsp;<…

### [34913736] Ways to Save Feature Now Working & Solve Ticket

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2013-03-27T00:17:49Z · Updated: 2020-12-16T15:13:56Z
- Actions:
  - `comment_value` → Thank you for signing up to the online energy saver program! We appreciate your participation. \n\nThe "Ways to Save" feature is now functioning.\n\nThank you for your patience.\n\nPlease let us know if you…
  - `status` → solved
  - `assignee_id` → 289189547

### [5900837291668] Write first reply and take ticket

- Status: `inactive`
- Restriction: all agents
- Usage: 1h=0, 24h=0, 7d=0, 30d=0
- Created: 2022-04-28T08:57:50Z · Updated: 2023-11-02T17:15:57Z
- Actions:
  - `comment_value_html` → <p>Hello {{ticket.requester.first_name}},</p><p><br></p><p>Your ticket has been received.</p>
  - `assignee_id` → current_user
  - `follower` → current_user

