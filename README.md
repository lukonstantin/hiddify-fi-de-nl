# hiddify-fi-de-nl

GitHub Actions refreshes the source pool hourly. The full pool is checked at
00:00 and 12:00 Moscow time; the currently published selections are rechecked
at 06:00 and 18:00. GitHub may delay scheduled jobs. No external monitoring or
client-side steps are required to update existing subscription URLs.

A passing candidate must transfer an HTTPS request through Xray, not just
accept a TCP connection. Current check support is VLESS and Trojan on common
transports, including VLESS XHTTP/REALITY; unsupported variants are not ranked.
The limits, in subscription order, are 20 / 30 / 20 / 20. Passing candidates are ranked by latency and failures over the last 24 hours
within the GitHub cache, then kept in rank order (at most two per host). If fewer than five qualify, that
subscription keeps its existing content. Checking from GitHub does not
establish availability on any particular mobile network.

The stage branch `happ-health-stage` runs the check without publication.
