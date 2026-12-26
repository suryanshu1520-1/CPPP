<!-- BEGIN:nextjs-agent-rules -->
# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` before writing any code. Heed deprecation notices.
<!-- END:nextjs-agent-rules -->

# Tri-Agent Protocol & Caveman Mode
All agents work under [TRI-AGENT-PROTOCOL.md](file:///c:/Users/bentn/OneDrive/Desktop/Tender%20Project/TRI-AGENT-PROTOCOL.md) roles.
Default communication format is Caveman style (terse, drop articles/filler, keep technical details byte-for-byte exact).

# Local CI Checks

Run exact checks matching `.github/workflows/ci.yml` before pushing:

## dashboard-ui
```bash
cd dashboard-ui
npm ci
npm run lint
npm run typecheck
npm run build
```

## query-worker
```bash
cd query-worker
npm ci
npm run typecheck
```

