# N1 Private TV v2 (pilot)
Separate from existing N1. The service does not proxy or scrape video, bypass DRM, or refresh expiring access controls. Use only feeds you have permission to access this way. No channel URLs or access keys belong in Git. Configure via Render Environment:
- N1_ACCESS_KEY: generate a random 32+ character URL-safe secret using a password manager.
- N1_CHANNELS_JSON: array of {"name":"Channel name","url":"https://example.org/authorized.m3u8"} entries (example placeholder only).
- Save and deploy; install https://YOUR-SERVICE.onrender.com/YOUR-ACCESS-KEY/manifest.json on Nuvio. Treat that link like a password. Nuvio account sync and hosting access logs may retain it. Rotate the key if exposed and reinstall. The application does not log URLs or keys; hosting-layer logging is outside its control.
- Without a valid key all addon routes return 404. /health reveals no configuration.
- No real feeds are bundled; existing N1 catalog and public routes unchanged. No automatic source health-check or backup failover in this pilot. Free Render may sleep; test on device before migration. The client sees the source URL when authorized, and broadcaster receives normal requests.
