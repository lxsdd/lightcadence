# Yeelight quota maintenance — read-only evidence review

Normal-LAN command budget and firmware uptime are different problems. Preserve
the original per-connection 60/minute and device-wide 144/minute attempt ledger,
including reads and restore reserve. A correlated native quota rejection is a
real rejection, not proof of firmware overflow; a local budget denial is not a
device error. The process-local budget cannot account for every external client.

Research references (not a hardware certification):
- [Yeelight firmware timer discussion](https://forum.yeelight.com/t/topic/15756):
  hypothesized 32-bit millisecond rollover at 2^32 ms (~49.71 days).
- [Yeelight Quota Guard reference](https://github.com/Nebur692/ha-yeelight-quota-guard/tree/d85e04b1a110175ec62aaa81a5eddea9082ab07d):
  developer-reported miIO recovery, 45-day preventive threshold. No code copied.
  This does not independently prove Color4 lockup cause or safe reboot behavior.

The existing authenticated physical engine command path accepts
`quota_maintenance_review` with `instance_id` and `samples` keyed by enrolled
Yeelight device identity. A sample contains only `ha_registry_id`, `model`,
`firmware`, `uptime_seconds` (nonnegative integer, explicitly converted by the
caller) and `observed_at` (Unix seconds, integer). Missing observations remain
unknown; a mismatched binding, invalid value or future timestamp rejects the
request. The 15-minute freshness policy is a software review choice, not a
device timing specification. Other firmware/model combinations remain
unestablished, not exempt. Samples are caller-reported, not direct authenticated
miIO observations; a low or wrapped counter does not prove a healthy device.
The review does not cache or persist samples and does not send any command.

The risk-profile review marks reported Color4 2.1.7_0039 uptime at 45 days as due,
and at/above the hypothesized rollover as a separate risk status. It reports
existing native rejection counts/hold and current local lease/reservation
conflicts without diagnosing firmware lockup. Active show or pending local
operation, unresolved/unavailable recovery, unverified external coordination,
unverified device uptime and missing restart authorization are blockers.
The response always has automatic restart disabled and reboot authorization
false. No miIO/token transport, HA schedule, external coordination proof or
restart action is implemented by this review. A review is not an execution
ticket.

Next distinct gates: authorized diagnostic-only identity-bound miIO uptime
provider and counter semantics; durable evidence across engine restart; a
single HA-owned maintenance authority coordinating with the existing device
leases and external writers; explicit owner-approved one-device maintenance
trial with acknowledged reboot, independently verified uptime and unchanged
power/color behavior, and post-restart LAN check. No blind retries, no
automatic power-on, no maintenance during a show, no cloud dependency or
parallel transport writers. Live device and installation acceptance are separate.
