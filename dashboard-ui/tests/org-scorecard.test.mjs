import { describe, it, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { Readable } from 'node:stream';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(__dirname, '..');

// Resolve Next.js `@/` alias and extensionless imports for Node's native ESM loader.
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith('@/')) {
      const basePath = path.join(projectRoot, 'src', specifier.slice(2));
      for (const candidate of [basePath, `${basePath}.ts`, `${basePath}.js`, `${basePath}.mjs`]) {
        try {
          return nextResolve(pathToFileURL(candidate).href, context);
        } catch {
          // try next extension
        }
      }
    }
    if (specifier === 'next/server') {
      return nextResolve('next/server.js', context);
    }
    return nextResolve(specifier, context);
  },
});

const { GetObjectCommand } = await import('@aws-sdk/client-s3');
const { getR2Client, fetchR2Json } = await import('@/lib/r2');
const { GET: getOrgScorecard } = await import('@/app/api/metrics/org-scorecard/route.js');
const { GET: getLegacyHhi } = await import('@/app/api/metrics/hhi/route.js');
const { GET: getLegacyBids } = await import('@/app/api/metrics/bids-distribution/route.js');
const { GET: getLegacyScatterplot } = await import('@/app/api/metrics/scatterplot/route.js');

function makeOrgProfile({ hhi = 3120, value = 950000000, vendorCount = 12 } = {}) {
  const vendors = Array.from({ length: vendorCount }, (_, i) => ({
    vendor: `Contractor ${i + 1}`,
    share: Number((35 / (i + 1)).toFixed(2)),
    value: Math.round(value / (i + 2)),
    contracts: 15 - (i % 10),
  }));

  const bidsDistribution = [
    { bids: '1 Bid', count: 140 },
    { bids: '2 Bids', count: 210 },
    { bids: '3 Bids', count: 320 },
    { bids: '4 Bids', count: 95 },
    { bids: '5+ Bids', count: 185 },
  ];

  const scatterplot = [
    {
      label: 'TDR-001',
      title: 'Highway Maintenance Phase I',
      department: 'Ministry of Road Transport',
      vendor: 'Contractor 1',
      value: 45000000,
      x: 78,
      y: 1,
      isAnomaly: 1,
    },
    {
      label: 'TDR-002',
      title: 'Bridge Inspection Services',
      department: 'Ministry of Road Transport',
      vendor: 'Contractor 2',
      value: 18000000,
      x: 42,
      y: 2,
      isAnomaly: 1,
    },
    {
      label: 'TDR-003',
      title: 'Standard Signaling Upgrade',
      department: 'Ministry of Road Transport',
      vendor: 'Contractor 3',
      value: 12000000,
      x: 19,
      y: 5,
      isAnomaly: 0,
    },
  ];

  return {
    summary: { hhi, value },
    vendors,
    bidsDistribution,
    scatterplot,
  };
}

describe('R2 singleton client', () => {
  let originalSend;
  let client;

  beforeEach(() => {
    client = getR2Client();
    originalSend = client.send;
  });

  afterEach(() => {
    client.send = originalSend;
  });

  it('returns the same S3Client instance across repeated getR2Client and fetchR2Json calls', async () => {
    const first = getR2Client();
    const second = getR2Client();
    assert.strictEqual(first, second, 'getR2Client() should return a singleton S3Client instance');

    let sendCalls = 0;
    first.send = async (cmd) => {
      sendCalls += 1;
      assert.ok(cmd instanceof GetObjectCommand);
      return { Body: Readable.from([JSON.stringify({ ok: true, call: sendCalls })]) };
    };

    const res1 = await fetchR2Json('orgs/test_a.json');
    const res2 = await fetchR2Json('orgs/test_b.json');

    assert.deepEqual(res1, { ok: true, call: 1 });
    assert.deepEqual(res2, { ok: true, call: 2 });
    assert.strictEqual(sendCalls, 2);
    assert.strictEqual(getR2Client(), first, 'getR2Client() must remain the same singleton after fetchR2Json');
  });
});

describe('GET /api/metrics/org-scorecard', () => {
  let client;
  let originalSend;
  let originalJsonParse;
  let originalWarn;

  beforeEach(() => {
    client = getR2Client();
    originalSend = client.send;
    originalJsonParse = JSON.parse;
    originalWarn = console.warn;
    console.warn = () => {};
  });

  afterEach(() => {
    client.send = originalSend;
    JSON.parse = originalJsonParse;
    console.warn = originalWarn;
  });

  it('returns HTTP 400 when org parameter is missing (matching legacy hhi route)', async () => {
    const req = new Request('http://localhost:3000/api/metrics/org-scorecard');
    const legacyReq = new Request('http://localhost:3000/api/metrics/hhi');

    const [res, legacyRes] = await Promise.all([getOrgScorecard(req), getLegacyHhi(legacyReq)]);
    assert.strictEqual(res.status, 400);
    assert.strictEqual(res.status, legacyRes.status);
    assert.deepEqual(await res.json(), await legacyRes.json());
  });

  it('executes exactly 1 R2 GetObjectCommand and 1 JSON.parse per request and matches legacy route outputs', async () => {
    const org = 'Ministry/Roads\\North';
    const profile = makeOrgProfile({ hhi: 3120, value: 950000000, vendorCount: 12 });
    const serialized = JSON.stringify(profile);

    const requestedKeys = [];
    let getObjectCalls = 0;
    let jsonParseCalls = 0;

    client.send = async (cmd) => {
      assert.ok(cmd instanceof GetObjectCommand);
      getObjectCalls += 1;
      requestedKeys.push(cmd.input.Key);
      return { Body: Readable.from([serialized]) };
    };

    JSON.parse = (...args) => {
      jsonParseCalls += 1;
      return originalJsonParse(...args);
    };

    // Consolidated endpoint: must do 1 GetObjectCommand and 1 JSON.parse
    const consolidatedRes = await getOrgScorecard(
      new Request(`http://localhost:3000/api/metrics/org-scorecard?org=${encodeURIComponent(org)}`)
    );
    assert.strictEqual(consolidatedRes.status, 200);
    assert.strictEqual(getObjectCalls, 1, 'Expected exactly 1 R2 GetObjectCommand per org-scorecard request');
    assert.strictEqual(jsonParseCalls, 1, 'Expected exactly 1 JSON.parse per org-scorecard request');
    assert.deepEqual(requestedKeys, ['orgs/Ministry_Roads_North.json']);

    const consolidatedBody = await consolidatedRes.json();

    // Compare against the 3 legacy routes
    const [hhiRes, bidsRes, scatterRes] = await Promise.all([
      getLegacyHhi(new Request(`http://localhost:3000/api/metrics/hhi?org=${encodeURIComponent(org)}`)),
      getLegacyBids(new Request(`http://localhost:3000/api/metrics/bids-distribution?org=${encodeURIComponent(org)}`)),
      getLegacyScatterplot(new Request(`http://localhost:3000/api/metrics/scatterplot?org=${encodeURIComponent(org)}`)),
    ]);

    assert.strictEqual(consolidatedBody.success, true);
    assert.strictEqual(consolidatedBody.org, org);
    assert.deepEqual(consolidatedBody.hhi, await hhiRes.json());
    assert.deepEqual(consolidatedBody.bidsDistribution, await bidsRes.json());
    assert.deepEqual(consolidatedBody.scatterplot, await scatterRes.json());
    assert.strictEqual(consolidatedBody.hhi.vendors.length, 10, 'Vendors must be sliced to top 10');
    assert.strictEqual(consolidatedBody.scatterplot.anomaliesCount, 2);
    assert.strictEqual(consolidatedBody.scatterplot.normalCount, 1);
  });

  it('matches HHI concentration and riskLevel thresholds across low, medium, and high buckets', async () => {
    const cases = [
      { hhi: 1499, expectedConcentration: 'highly_unconcentrated', expectedRisk: 'low' },
      { hhi: 1500, expectedConcentration: 'moderately_concentrated', expectedRisk: 'medium' },
      { hhi: 2500, expectedConcentration: 'moderately_concentrated', expectedRisk: 'medium' },
      { hhi: 2501, expectedConcentration: 'highly_concentrated', expectedRisk: 'high' },
    ];

    for (const tc of cases) {
      const profile = makeOrgProfile({ hhi: tc.hhi, vendorCount: 3 });
      client.send = async () => ({ Body: Readable.from([JSON.stringify(profile)]) });

      const url = `http://localhost:3000/api/metrics/org-scorecard?org=Dept-${tc.hhi}`;
      const legacyUrl = `http://localhost:3000/api/metrics/hhi?org=Dept-${tc.hhi}`;

      const res = await getOrgScorecard(new Request(url));
      const body = await res.json();
      const legacyBody = await (await getLegacyHhi(new Request(legacyUrl))).json();

      assert.strictEqual(body.hhi.concentration, tc.expectedConcentration);
      assert.strictEqual(body.hhi.riskLevel, tc.expectedRisk);
      assert.deepEqual(body.hhi, legacyBody);
    }
  });

  it('returns exact legacy fallback payloads when org profile is missing in R2', async () => {
    const org = 'Nonexistent Department';
    const originalError = console.error;
    console.error = () => {};

    try {
      client.send = async () => {
        throw new Error('NoSuchKey');
      };

      const consolidatedRes = await getOrgScorecard(
        new Request(`http://localhost:3000/api/metrics/org-scorecard?org=${encodeURIComponent(org)}`)
      );
      const consolidatedBody = await consolidatedRes.json();

      const [hhiRes, bidsRes, scatterRes] = await Promise.all([
        getLegacyHhi(new Request(`http://localhost:3000/api/metrics/hhi?org=${encodeURIComponent(org)}`)),
        getLegacyBids(new Request(`http://localhost:3000/api/metrics/bids-distribution?org=${encodeURIComponent(org)}`)),
        getLegacyScatterplot(new Request(`http://localhost:3000/api/metrics/scatterplot?org=${encodeURIComponent(org)}`)),
      ]);

      assert.strictEqual(consolidatedRes.status, 200);
      assert.strictEqual(consolidatedBody.success, true);
      assert.deepEqual(consolidatedBody.hhi, await hhiRes.json());
      assert.deepEqual(consolidatedBody.bidsDistribution, await bidsRes.json());
      assert.deepEqual(consolidatedBody.scatterplot, await scatterRes.json());
    } finally {
      console.error = originalError;
    }
  });
});

describe('Dashboard client regression guards (page.js)', () => {
  const pageSource = readFileSync(path.join(projectRoot, 'src/app/page.js'), 'utf8');

  it('uses consolidated /api/metrics/org-scorecard in fetchScorecardData instead of 3 separate R2 routes', () => {
    const fnMatch = pageSource.match(/const fetchScorecardData = async[\s\S]*?finally \{[\s\S]*?\};/);
    assert.ok(fnMatch, 'fetchScorecardData should exist in page.js');
    const body = fnMatch[0];

    assert.match(body, /\/api\/metrics\/org-scorecard\?org=/);
    assert.match(body, /\/api\/metrics\/iri\?org=/);
    assert.doesNotMatch(body, /\/api\/metrics\/hhi\?org=/);
    assert.doesNotMatch(body, /\/api\/metrics\/bids-distribution\?org=/);
    assert.doesNotMatch(body, /\/api\/metrics\/scatterplot\?org=/);
    assert.doesNotMatch(body, /setScatterplotData\(/, 'fetchScorecardData must not overwrite global scatterplotData');
    assert.match(body, /setScorecardScatterplot\(/);
  });

  it('clears drilldown and stakeholder lens without calling fetchMacroData', () => {
    assert.doesNotMatch(
      pageSource,
      /btnCloseScorecard[\s\S]*?fetchMacroData\(/,
      'Clear Drilldown must not trigger fetchMacroData()'
    );
    assert.match(
      pageSource,
      /data=\{toScatterplotPoints\(activeScorecard && scorecardScatterplot\.length > 0 \? scorecardScatterplot : scatterplotData\)\}/
    );
  });

  it('gates fetchSankeyData behind activeTab === vendor and tracks last fetched org', () => {
    assert.match(
      pageSource,
      /if \(activeTab !== 'vendor'\) return;[\s\S]*?lastSankeyOrgRef\.current === sankeyOrg[\s\S]*?fetchSankeyData\(sankeyOrg\)/
    );
  });
});
