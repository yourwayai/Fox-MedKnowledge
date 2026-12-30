#!/usr/bin/env node
/**
 * Capture real-stack README screenshots from a running Docker Compose stack.
 *
 * Prerequisites: stack running at --base-url with a mock OpenAI-compatible
 * provider reachable from the API container at http://localhost:8080/v1
 * (see scripts/ci/docker-compose.screenshots.yml). The script configures the
 * provider via the real API, uploads a synthetic PDF through the real UI,
 * rebuilds embeddings, opens the lazy PDF.js reader, opens the chemistry
 * verification drawer, asks a cited RAG question and clicks the citation.
 */
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';

function parseArgs(argv) {
  const args = {
    baseUrl: 'http://localhost:3000',
    pdf: '/tmp/fox-smoke/smoke.pdf',
    outDir: path.resolve(process.cwd(), '../../docs/assets/screenshots'),
  };
  for (let i = 2; i < argv.length; i += 1) {
    const key = argv[i];
    const value = argv[i + 1];
    if (key === '--base-url') { args.baseUrl = value; i += 1; }
    else if (key === '--pdf') { args.pdf = value; i += 1; }
    else if (key === '--out-dir') { args.outDir = path.resolve(value); i += 1; }
  }
  return args;
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function api(baseUrl, pathname, options = {}) {
  const response = await fetch(`${baseUrl}${pathname}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  });
  const text = await response.text();
  let body = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = text; }
  if (!response.ok) {
    throw new Error(`${options.method || 'GET'} ${pathname} -> ${response.status}: ${text.slice(0, 300)}`);
  }
  return body;
}

async function waitHealth(baseUrl, timeoutMs = 180000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const body = await api(baseUrl, '/health');
      if (body?.status === 'ok') return;
    } catch {
      // still starting
    }
    await sleep(2000);
  }
  throw new Error('API did not become healthy in time');
}

async function ensureProvider(baseUrl) {
  const existing = await api(baseUrl, '/api/v1/settings/providers');
  let provider = Array.isArray(existing)
    ? existing.find((item) => item.display_name === 'Screenshot Mock Provider')
    : null;
  if (!provider) {
    provider = await api(baseUrl, '/api/v1/settings/providers', {
      method: 'POST',
      body: JSON.stringify({
        provider: 'openai-compatible',
        display_name: 'Screenshot Mock Provider',
        base_url: 'http://localhost:8080/v1',
        model_name: 'mock-model',
        api_key: 'sk-mock-screenshot-1234',
        capabilities: ['chat', 'embedding'],
        embedding_dimension: 4,
        is_default: true,
        is_default_embedding: true,
      }),
    });
  }
  for (let attempt = 0; attempt < 15; attempt += 1) {
    try {
      const result = await api(baseUrl, `/api/v1/settings/providers/${provider.id}/test`, {
        method: 'POST',
      });
      if (result?.ok) return provider;
    } catch {
      // sidecar may still be starting
    }
    await sleep(1000);
  }
  throw new Error('Mock provider connection test did not pass');
}

async function main() {
  const args = parseArgs(process.argv);
  const baseUrl = args.baseUrl.replace(/\/$/, '');
  fs.mkdirSync(args.outDir, { recursive: true });
  if (!fs.existsSync(args.pdf)) throw new Error(`PDF not found: ${args.pdf}`);

  await waitHealth(baseUrl);

  let browser;
  try {
    browser = await chromium.launch({ args: ['--no-sandbox'] });
  } catch {
    browser = await chromium.launch({ channel: 'chrome', args: ['--no-sandbox'] });
  }
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));

  try {
    await page.goto(baseUrl, { waitUntil: 'domcontentloaded' });
    await page.locator('.fox-chat-header').waitFor({ timeout: 30000 });

    // 1) Document library with a parsed/ready document.
    await page.getByRole('button', { name: 'PDF 文献库' }).click();
    await page.locator('input[data-fox-pdf-upload]').waitFor({ timeout: 15000 });
    await page.locator('input[data-fox-pdf-upload]').setInputFiles(args.pdf);
    await page.getByText('已就绪').waitFor({ timeout: 90000 });
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(args.outDir, '01-document-library.png') });
    console.log('✓ captured 01-document-library.png');

    // Configure the mock provider after parsing, then apply a manual SMILES
    // correction so the structure drawer shows both the crop and RDKit SVG.
    await ensureProvider(baseUrl);
    console.log('✓ mock provider configured and tested');
    const docs = await api(baseUrl, '/api/v1/documents');
    const readyDoc = docs.items.find((item) => item.status === 'ready');
    if (!readyDoc) throw new Error('No ready document found after upload');
    const structures = await api(baseUrl, `/api/v1/documents/${readyDoc.id}/structures`);
    if (structures.total > 0) {
      await api(baseUrl, `/api/v1/structures/${structures.items[0].id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          smiles: 'CC(=O)Oc1ccccc1C(=O)O',
          note: 'Corrected manually after checking the source figure.',
        }),
      });
      console.log('✓ structure SMILES corrected for the review screenshot');
    }

    // Ensure the document is indexed for RAG.
    const rebuild = await api(baseUrl, '/api/v1/settings/embeddings/rebuild', { method: 'POST' });
    for (const jobId of rebuild.jobs || []) {
      for (let attempt = 0; attempt < 60; attempt += 1) {
        const job = await api(baseUrl, `/api/v1/jobs/${jobId}`);
        if (job.status === 'succeeded') break;
        if (job.status === 'failed' || job.status === 'cancelled') {
          throw new Error(`Index job failed: ${JSON.stringify(job)}`);
        }
        await sleep(1000);
      }
    }
    console.log(`✓ embeddings ready (${rebuild.documents} document(s))`);

    // 2) Open reader, open the structure verification drawer.
    await page.getByRole('button', { name: '打开阅读' }).click();
    await page.locator('.fox-pdf-page canvas').waitFor({ timeout: 30000 });
    const pin = page.locator('[data-structure-pin]').first();
    await pin.waitFor({ timeout: 15000 });
    await pin.click();
    await page.locator('[data-structure-drawer]').waitFor({ timeout: 10000 });
    await page.waitForFunction(() => {
      const images = Array.from(document.querySelectorAll('[data-structure-drawer] img'));
      return images.length >= 2 && images.every((img) => img.complete && img.naturalWidth > 0);
    }, { timeout: 15000 });
    await page.waitForTimeout(600);
    await page.screenshot({ path: path.join(args.outDir, '03-structure-review.png') });
    console.log('✓ captured 03-structure-review.png');

    // 3) Ask a cited RAG question and click the citation to highlight its bbox.
    await page.locator('[data-close-structure-drawer]').click();
    await page.locator('[data-structure-drawer]').waitFor({ state: 'hidden', timeout: 5000 });
    const questionInput = page.getByPlaceholder('就这篇文档提问…');
    await questionInput.waitFor({ timeout: 10000 });
    await questionInput.fill('How does aspirin work?');
    await questionInput.press('Enter');
    await page.locator('[data-pdf-citation="1"]').waitFor({ timeout: 60000 });
    await page.waitForTimeout(500);
    await page.locator('[data-pdf-citation="1"]').click();
    await page.locator('[data-bbox-block][data-bbox-selected="true"]').first().waitFor({ timeout: 10000 });
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(args.outDir, '02-pdf-reader-citation.png') });
    console.log('✓ captured 02-pdf-reader-citation.png');
  } finally {
    await context.close();
    await browser.close();
  }
  if (errors.length > 0) {
    console.warn('Page errors observed:', errors.slice(0, 5));
  }
}

main().catch((error) => {
  console.error('✗ Screenshot capture failed:', error);
  process.exitCode = 1;
});
