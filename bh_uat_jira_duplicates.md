# BH UAT — ZD tickets vs Jira duplicates (read-only)

Base set: `bh_uat_tickets.csv` (BH, assignee=me, UAT in description/comments).

**Duplicate rule:** ≥2 Jira issues that are linked on the ZD ticket **or** explicitly reference that ZD ID
(`ZD-#####`, `tickets/#####`, or “Imported from Zendesk ticket #…”).
If the ZD Jira field points at an issue that strongly references a *different* ZD, that link is treated as mistaken and excluded.

**Jira by me** = earliest related issue created by you (Liron).
**Duplicated Jiras** = other related issues (usually Alex Law `ZD-` / import tickets, or BHIOAPPDEV copies later marked Won’t Do).

No Jira tickets were changed.

Total ZD: **48** · With duplicates: **18**

### Notes

- ZD #37129 links BHSO-2246 but that Jira strongly references ZD ['37122'] — excluded as false link

## Suspected duplicates

| ZD | ZD status | Jira by me | My status | Duplicate Jira(s) | Dup status |
|---:|---|---|---|---|---|
| [37016](https://c3energy.zendesk.com/agent/tickets/37016) | solved | BHSO-2203 | In Progress | BHIOAPPDEV-2457 (Won't Do; Alex Law) | Won't Do |
| [37017](https://c3energy.zendesk.com/agent/tickets/37017) | solved | BHSO-2204 | In Progress | BHIOAPPDEV-2456 (Won't Do; Alex Law) | Won't Do |
| [37018](https://c3energy.zendesk.com/agent/tickets/37018) | solved | BHSO-2205 | To Do | BHIOAPPDEV-2455 (Won't Do; Alex Law) | Won't Do |
| [37019](https://c3energy.zendesk.com/agent/tickets/37019) | solved | BHSO-2206 | In Progress | BHIOAPPDEV-2454 (Won't Do; Alex Law) | Won't Do |
| [37020](https://c3energy.zendesk.com/agent/tickets/37020) | solved | BHSO-2207 | In Progress | BHIOAPPDEV-2453 (Won't Do; Alex Law) | Won't Do |
| [37021](https://c3energy.zendesk.com/agent/tickets/37021) | solved | BHSO-2208 | In Progress | BHIOAPPDEV-2452 (Won't Do; Alex Law) | Won't Do |
| [37023](https://c3energy.zendesk.com/agent/tickets/37023) | solved | BHSO-2209 | In Progress | BHIOAPPDEV-2451 (Won't Do; Alex Law) | Won't Do |
| [37024](https://c3energy.zendesk.com/agent/tickets/37024) | solved | BHSO-2210 | In Progress | BHIOAPPDEV-2450 (Won't Do; Alex Law) | Won't Do |
| [37025](https://c3energy.zendesk.com/agent/tickets/37025) | solved | BHSO-2211 | To Do | BHIOAPPDEV-2449 (Won't Do; Alex Law) | Won't Do |
| [37026](https://c3energy.zendesk.com/agent/tickets/37026) | solved | BHSO-2212 | In Progress | BHIOAPPDEV-2448 (Won't Do; Alex Law) | Won't Do |
| [37058](https://c3energy.zendesk.com/agent/tickets/37058) | solved | — | — | BHIOAPPDEV-2439 (Won't Do; Alex Law), BHSO-2216 (MORE INFO; Alex Law) | Won't Do, MORE INFO |
| [37076](https://c3energy.zendesk.com/agent/tickets/37076) | solved | — | — | BHIOAPPDEV-2459 (Won't Do; Alex Law), BHSO-2226 (In Progress; Alex Law) | Won't Do, In Progress |
| [37120](https://c3energy.zendesk.com/agent/tickets/37120) | solved | BHSO-2236 | To Do | BHSO-2244 (Done; Alex Law) | Done |
| [37121](https://c3energy.zendesk.com/agent/tickets/37121) | solved | BHSO-2237 | To Do | BHSO-2245 (Done; Alex Law) | Done |
| [37122](https://c3energy.zendesk.com/agent/tickets/37122) | solved | BHSO-2238 | To Do | BHSO-2246 (Done; Alex Law) | Done |
| [37131](https://c3energy.zendesk.com/agent/tickets/37131) | solved | BHSO-2239 | To Do | BHSO-2249 (Done; Alex Law) | Done |
| [37132](https://c3energy.zendesk.com/agent/tickets/37132) | solved | BHSO-2240 | In Progress | BHSO-2250 (Done; Alex Law) | Done |
| [37196](https://c3energy.zendesk.com/agent/tickets/37196) | solved | BHSO-2242 | To Do | BHSO-2257 (Done; Alex Law) | Done |

## Full list (all 48 BH UAT ZD tickets)

| ZD | ZD status | Jira by me | My status | Duplicated Jiras | Dup statuses | Linked on ZD |
|---:|---|---|---|---|---|---|
| [37016](https://c3energy.zendesk.com/agent/tickets/37016) | solved | BHSO-2203 | In Progress | BHIOAPPDEV-2457 (Won't Do; Alex Law) | Won't Do | BHSO-2203 |
| [37017](https://c3energy.zendesk.com/agent/tickets/37017) | solved | BHSO-2204 | In Progress | BHIOAPPDEV-2456 (Won't Do; Alex Law) | Won't Do | BHSO-2204 |
| [37018](https://c3energy.zendesk.com/agent/tickets/37018) | solved | BHSO-2205 | To Do | BHIOAPPDEV-2455 (Won't Do; Alex Law) | Won't Do | BHSO-2205 |
| [37019](https://c3energy.zendesk.com/agent/tickets/37019) | solved | BHSO-2206 | In Progress | BHIOAPPDEV-2454 (Won't Do; Alex Law) | Won't Do | BHSO-2206 |
| [37020](https://c3energy.zendesk.com/agent/tickets/37020) | solved | BHSO-2207 | In Progress | BHIOAPPDEV-2453 (Won't Do; Alex Law) | Won't Do | BHSO-2207 |
| [37021](https://c3energy.zendesk.com/agent/tickets/37021) | solved | BHSO-2208 | In Progress | BHIOAPPDEV-2452 (Won't Do; Alex Law) | Won't Do | BHSO-2208 |
| [37023](https://c3energy.zendesk.com/agent/tickets/37023) | solved | BHSO-2209 | In Progress | BHIOAPPDEV-2451 (Won't Do; Alex Law) | Won't Do | BHSO-2209 |
| [37024](https://c3energy.zendesk.com/agent/tickets/37024) | solved | BHSO-2210 | In Progress | BHIOAPPDEV-2450 (Won't Do; Alex Law) | Won't Do | BHSO-2210 |
| [37025](https://c3energy.zendesk.com/agent/tickets/37025) | solved | BHSO-2211 | To Do | BHIOAPPDEV-2449 (Won't Do; Alex Law) | Won't Do | BHSO-2211 |
| [37026](https://c3energy.zendesk.com/agent/tickets/37026) | solved | BHSO-2212 | In Progress | BHIOAPPDEV-2448 (Won't Do; Alex Law) | Won't Do | BHSO-2212 |
| [37058](https://c3energy.zendesk.com/agent/tickets/37058) | solved | — | — | BHIOAPPDEV-2439 (Won't Do; Alex Law), BHSO-2216 (MORE INFO; Alex Law) | Won't Do, MORE INFO | BHSO-2216 |
| [37076](https://c3energy.zendesk.com/agent/tickets/37076) | solved | — | — | BHIOAPPDEV-2459 (Won't Do; Alex Law), BHSO-2226 (In Progress; Alex Law) | Won't Do, In Progress | — |
| [37120](https://c3energy.zendesk.com/agent/tickets/37120) | solved | BHSO-2236 | To Do | BHSO-2244 (Done; Alex Law) | Done | BHSO-2236, BHSO-2244 |
| [37121](https://c3energy.zendesk.com/agent/tickets/37121) | solved | BHSO-2237 | To Do | BHSO-2245 (Done; Alex Law) | Done | BHSO-2237 |
| [37122](https://c3energy.zendesk.com/agent/tickets/37122) | solved | BHSO-2238 | To Do | BHSO-2246 (Done; Alex Law) | Done | BHSO-2238 |
| [37131](https://c3energy.zendesk.com/agent/tickets/37131) | solved | BHSO-2239 | To Do | BHSO-2249 (Done; Alex Law) | Done | BHSO-2239 |
| [37132](https://c3energy.zendesk.com/agent/tickets/37132) | solved | BHSO-2240 | In Progress | BHSO-2250 (Done; Alex Law) | Done | BHSO-2240 |
| [37196](https://c3energy.zendesk.com/agent/tickets/37196) | solved | BHSO-2242 | To Do | BHSO-2257 (Done; Alex Law) | Done | BHSO-2242 |
| [36527](https://c3energy.zendesk.com/agent/tickets/36527) | open | — | — | — | — | SO-10160 |
| [36596](https://c3energy.zendesk.com/agent/tickets/36596) | open | SO-10219 | Open | — | — | SO-10219 |
| [36597](https://c3energy.zendesk.com/agent/tickets/36597) | open | SO-10218 | Open | — | — | SO-10218 |
| [36616](https://c3energy.zendesk.com/agent/tickets/36616) | open | SO-10220 | Open | — | — | SO-10220 |
| [37174](https://c3energy.zendesk.com/agent/tickets/37174) | open | BHSO-2241 | In Progress | — | — | BHSO-2241 |
| [37130](https://c3energy.zendesk.com/agent/tickets/37130) | pending | — | — | — | — | BHSO-2248 |
| [37072](https://c3energy.zendesk.com/agent/tickets/37072) | solved | BHSO-2213 | To Do | — | — | BHSO-2213 |
| [37073](https://c3energy.zendesk.com/agent/tickets/37073) | solved | BHSO-2214 | To Do | — | — | BHSO-2214 |
| [37074](https://c3energy.zendesk.com/agent/tickets/37074) | solved | BHSO-2215 | To Do | — | — | BHSO-2215 |
| [37092](https://c3energy.zendesk.com/agent/tickets/37092) | solved | BHSO-2228 | To Do | — | — | BHSO-2228 |
| [37093](https://c3energy.zendesk.com/agent/tickets/37093) | solved | BHSO-2229 | In Progress | — | — | BHSO-2229 |
| [37094](https://c3energy.zendesk.com/agent/tickets/37094) | solved | BHSO-2230 | Not Applicable | — | — | BHSO-2230 |
| [37095](https://c3energy.zendesk.com/agent/tickets/37095) | solved | BHSO-2231 | To Do | — | — | BHSO-2231 |
| [37096](https://c3energy.zendesk.com/agent/tickets/37096) | solved | BHSO-2232 | To Do | — | — | BHSO-2232 |
| [37097](https://c3energy.zendesk.com/agent/tickets/37097) | solved | BHSO-2233 | To Do | — | — | BHSO-2233 |
| [37098](https://c3energy.zendesk.com/agent/tickets/37098) | solved | BHSO-2234 | To Do | — | — | BHSO-2234 |
| [37101](https://c3energy.zendesk.com/agent/tickets/37101) | solved | BHSO-2235 | To Do | — | — | BHSO-2235 |
| [37115](https://c3energy.zendesk.com/agent/tickets/37115) | solved | BHIOAPPDEV-2468 | To Do | — | — | BHIOAPPDEV-2468 |
| [37116](https://c3energy.zendesk.com/agent/tickets/37116) | solved | BHIOAPPDEV-2469 | To Do | — | — | BHIOAPPDEV-2469 |
| [37117](https://c3energy.zendesk.com/agent/tickets/37117) | solved | BHIOAPPDEV-2470 | To Do | — | — | BHIOAPPDEV-2470 |
| [37118](https://c3energy.zendesk.com/agent/tickets/37118) | solved | — | — | — | — | BHSO-2243 |
| [37119](https://c3energy.zendesk.com/agent/tickets/37119) | solved | BHIOAPPDEV-2471 | To Do | — | — | BHIOAPPDEV-2471 |
| [37125](https://c3energy.zendesk.com/agent/tickets/37125) | solved | BHIOAPPDEV-2472 | To Do | — | — | BHIOAPPDEV-2472 |
| [37126](https://c3energy.zendesk.com/agent/tickets/37126) | solved | BHIOAPPDEV-2473 | To Do | — | — | BHIOAPPDEV-2473 |
| [37129](https://c3energy.zendesk.com/agent/tickets/37129) | solved | — | — | — | — | BHSO-2246 |
| [37146](https://c3energy.zendesk.com/agent/tickets/37146) | solved | BHIOAPPDEV-2474 | To Do | — | — | BHIOAPPDEV-2474 |
| [37147](https://c3energy.zendesk.com/agent/tickets/37147) | solved | BHIOAPPDEV-2475 | To Do | — | — | BHIOAPPDEV-2475 |
| [37148](https://c3energy.zendesk.com/agent/tickets/37148) | solved | BHIOAPPDEV-2476 | To Do | — | — | BHIOAPPDEV-2476 |
| [37149](https://c3energy.zendesk.com/agent/tickets/37149) | solved | BHIOAPPDEV-2477 | To Do | — | — | BHIOAPPDEV-2477 |
| [37150](https://c3energy.zendesk.com/agent/tickets/37150) | solved | BHIOAPPDEV-2478 | To Do | — | — | BHIOAPPDEV-2478 |
