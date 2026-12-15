# hiddify-fi-de-nl

GitHub Actions refreshes the four existing subscription URLs every hour (at minute 17). The builder keeps the broad source pool, excluding malformed and duplicate configurations and applying each profile’s existing selection rules. There is no top-N cap. A failed connection from GitHub is not proof of failure on a mobile operator and is not used to remove candidates. A source outage that yields too few candidates leaves the prior subscription intact.

Test reachability in the Hiddify app on the network where the VPN will be used. The former Xray health-check code is retained for reference and is not run by the production workflow.

## Separate Hiddify Mobile Trial

`mobile-trial.txt` uses only configurations already present in the four wide
outputs. It targets 26 entries: an 18-entry baseline plus an eight-entry daily
rotation (Moscow time), subject to source changes and user-confirmed pins.
It balances connection types and limits repeated IP prefixes or domain groups.
Those are diversity heuristics, not independent providers or reachability tests.
Report the short Trial ID after testing a real site on mobile data so a confirmed
node can be pinned in `mobile-trial-pins.txt` while it remains in the source.
The original four subscription URLs are unaffected.
