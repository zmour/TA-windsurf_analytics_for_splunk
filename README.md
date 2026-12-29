Windsurf Team Analytics Add-on for Splunk

**Download:** [TA-windsurf_analytics_for_splunk.tgz](https://github.com/zmour/TA-windsurf_analytics_for_splunk/releases/latest)
Version 1.1.0 - Author: Ali Zemour (ali.zemour@gmail.com)

Collects the Windsurf Enterprise usage: per-user activity and credits, and Cascade runs, lines accepted, models and tool usage through the vendor REST API (https://docs.windsurf.com/plugins/accounts/api-reference/analytics-api-introduction). Events are written as JSON (`sourcetype=windsurf:user`, `sourcetype=windsurf:cascade`); each input keeps a checkpoint so nothing is collected twice, retries 429 and 5xx errors with backoff, and sends every call through the add-on proxy. The API key is stored encrypted in Splunk and never written to events or logs.

INSTALLATION
Install on a heavy forwarder or on the search head (Splunk Cloud: IDM or Victoria search head). Add an account with the vendor API key, set the proxy if needed, then create an input.

USAGE
- `sourcetype=windsurf:user`: user activity.
- `sourcetype=windsurf:cascade`: cascade analytics.
- Default interval: 5 minutes for event logs, 1 hour for analytics.

CONFIGURATION
Configuration page (Splunk add-on standard): Account (secrets are stored encrypted in Splunk), Proxy (used by every outbound request), Logging (log level).

SUPPORT
Developer supported: ali.zemour@gmail.com

RELEASE NOTES
1.1.0
- Security: the apiKey field returned by the vendor is never written to events.
- Changed: Cascade analytics are now one event per day, run or tool, with a metric field (cascadeLines, cascadeRuns, cascadeToolUsage).
- New icons.

## License

Apache-2.0. Bundled libraries keep their own license.
