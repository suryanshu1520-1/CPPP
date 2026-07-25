import { S3Client, GetObjectCommand } from '@aws-sdk/client-s3';
import { readFile } from 'node:fs/promises';
import path from 'node:path';

// Endpoint + bucket are non-secret account/bucket identifiers (like the Supabase
// project URL) — safe to default in code so a missing R2_ENDPOINT env var can't
// silently send requests to the wrong host. Overridable via env.
const R2_ENDPOINT =
  process.env.R2_ENDPOINT ||
  'https://3d705866c73b85338f235ec768a71a07.r2.cloudflarestorage.com';
const R2_BUCKET = process.env.R2_BUCKET_NAME || 'tendertrace';

// The access key ID + secret are the actual credentials and stay in env.
// Tolerate the common name variants people save from Cloudflare's "S3 API"
// credentials panel (it labels them "Access Key ID" / "Secret Access Key").
function firstEnv(...names: string[]): string {
  for (const n of names) {
    const v = process.env[n];
    if (v) return v;
  }
  return '';
}

// Read lazily (per call, not at module load) so a dev sandbox that sets env at
// runtime is honoured, and so the local-data path works with no creds at all.
function r2AccessKey(): string {
  return firstEnv('R2_ACCESS_KEY_ID', 'R2_Access_Key_ID_S3', 'R2_ACCESS_KEY_ID_S3');
}
function r2SecretKey(): string {
  return firstEnv('R2_SECRET_ACCESS_KEY', 'R2_Secret_Access_Key');
}
function hasR2Credentials(): boolean {
  return Boolean(r2AccessKey() && r2SecretKey());
}

/** USE_LOCAL_DATA=true|1 forces the local cleaned dataset, bypassing R2 entirely. */
function preferLocalData(): boolean {
  const raw = (process.env.USE_LOCAL_DATA || '').trim().toLowerCase();
  return raw === 'true' || raw === '1';
}

function getR2Client() {
  return new S3Client({
    endpoint: R2_ENDPOINT,
    credentials: {
      accessKeyId: r2AccessKey(),
      secretAccessKey: r2SecretKey(),
    },
    region: 'auto',
  });
}

/** Local mirror of the R2 keyspace, written by scripts/precompute_from_staging.py. */
function localDataDir(): string {
  return path.join(process.cwd(), 'public', 'data');
}

/**
 * Map an R2 key to a file under public/data, refusing anything that escapes the
 * directory (keys such as `orgs/<name>.json` are built from user input upstream).
 */
function resolveLocalPath(key: string): string {
  const dir = localDataDir();
  const relative = path.normalize(key).replace(/^[\\/]+/, '');
  const full = path.join(dir, relative);
  const inside = path.relative(dir, full);
  if (!inside || inside.startsWith('..') || path.isAbsolute(inside)) {
    throw new Error(`refusing to read outside public/data: ${key}`);
  }
  return full;
}

async function fetchFromR2(key: string): Promise<any> {
  const r2Client = getR2Client();
  const response = await r2Client.send(new GetObjectCommand({
    Bucket: R2_BUCKET,
    Key: key,
  }));

  const stream = response.Body;
  if (!stream) {
    throw new Error('R2 response body is empty');
  }

  const data = await new Promise<string>((resolve, reject) => {
    let result = '';
    const readableStream = stream as any;
    readableStream.on('data', (chunk: any) => { result += chunk.toString(); });
    readableStream.on('end', () => resolve(result));
    readableStream.on('error', reject);
  });

  return JSON.parse(data);
}

async function fetchFromLocal(key: string): Promise<{ data: any; file: string }> {
  const file = resolveLocalPath(key);
  const raw = await readFile(file, 'utf8');
  return { data: JSON.parse(raw), file };
}

function describe(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/**
 * Fetch precomputed JSON by key, from Cloudflare R2 with a local fallback.
 *
 * Order: R2 (unless USE_LOCAL_DATA or credentials missing) → public/data/<key>.
 * Exactly one info-level line per call records which source served the data.
 * If both sources fail this throws — it never invents placeholder numbers.
 */
export async function fetchR2Json(key: string): Promise<any> {
  let skipReason = '';
  if (preferLocalData()) {
    skipReason = 'skipped (USE_LOCAL_DATA set)';
  } else if (!hasR2Credentials()) {
    skipReason = 'skipped (no R2 credentials in env)';
  }

  let r2Failure = skipReason;
  if (!skipReason) {
    try {
      const data = await fetchFromR2(key);
      console.info(`[data] source=r2 key=${key} bucket=${R2_BUCKET}`);
      return data;
    } catch (error) {
      r2Failure = describe(error);
      console.warn(`[data] r2 fetch failed key=${key}: ${r2Failure} — trying local public/data`);
    }
  }

  try {
    const { data, file } = await fetchFromLocal(key);
    console.info(`[data] source=local key=${key} file=${file} reason=${r2Failure}`);
    return data;
  } catch (localError) {
    const localFailure = describe(localError);
    console.error(`[data] no source for key=${key} — r2: ${r2Failure} | local: ${localFailure}`);
    throw new Error(
      `Unable to load "${key}" from R2 or local public/data. r2: ${r2Failure}; local: ${localFailure}`,
      { cause: localError },
    );
  }
}
