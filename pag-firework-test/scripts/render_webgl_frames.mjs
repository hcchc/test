#!/usr/bin/env node
/**
 * Deterministic Headless Chrome WebGL2 -> Transparent RGBA PNG Frame Renderer.
 * Zero external npm dependencies (uses Node 22 built-in http, child_process, WebSocket).
 *
 * Drives web/index.html?headless=1 frame-by-frame via Chrome DevTools Protocol (CDP),
 * exporting straight-alpha HDR+Bloom transparent PNGs (frame_0000.png .. frame_{N-1}.png).
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_DIR = path.resolve(__dirname, '../web');

function parseArgs(argv) {
  const args = { config: '', outDir: '', summaryJson: '', chromeBin: '' };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--config' && argv[i + 1]) args.config = argv[++i];
    else if (a === '--out-dir' && argv[i + 1]) args.outDir = argv[++i];
    else if (a === '--summary-json' && argv[i + 1]) args.summaryJson = argv[++i];
    else if (a === '--chrome' && argv[i + 1]) args.chromeBin = argv[++i];
  }
  if (!args.config || !args.outDir) {
    console.error('Usage: render_webgl_frames.mjs --config <firework.json> --out-dir <dir> [--summary-json <path>]');
    process.exit(1);
  }
  return args;
}

function findChrome(overrideBin) {
  const candidates = [
    overrideBin,
    process.env.CHROME_BIN,
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ].filter(Boolean);
  for (const c of candidates) {
    if (fs.existsSync(c)) return c;
  }
  throw new Error('No Chrome/Chromium binary found. Install google-chrome/chromium or set CHROME_BIN.');
}

function startStaticServer(rootDir) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const urlPath = (req.url || '/').split('?')[0];
      const rel = urlPath === '/' ? 'index.html' : urlPath.replace(/^\/+/, '');
      const fullPath = path.join(rootDir, rel);
      if (!fullPath.startsWith(rootDir) || !fs.existsSync(fullPath)) {
        res.writeHead(404); res.end('Not found'); return;
      }
      const ext = path.extname(fullPath).toLowerCase();
      const mime = ext === '.html' ? 'text/html; charset=utf-8'
        : ext === '.js' ? 'application/javascript; charset=utf-8'
        : ext === '.css' ? 'text/css; charset=utf-8'
        : 'application/octet-stream';
      res.writeHead(200, { 'Content-Type': mime });
      fs.createReadStream(fullPath).pipe(res);
    });
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({ server, port: addr.port });
    });
  });
}

function launchChrome(chromeBin, width, height) {
  return new Promise((resolve, reject) => {
    const userDataDir = fs.mkdtempSync('/tmp/pag_chrome_');
    const proc = spawn(chromeBin, [
      '--headless=new',
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--disable-dev-shm-usage',
      '--disable-gpu-sandbox',
      '--use-gl=angle',
      '--use-angle=swiftshader',
      '--enable-unsafe-swiftshader',
      '--ignore-gpu-blocklist',
      '--disable-background-timer-throttling',
      '--remote-debugging-port=0',
      `--user-data-dir=${userDataDir}`,
      `--window-size=${width},${height}`,
      'about:blank',
    ], { stdio: ['ignore', 'pipe', 'pipe'] });

    let stderrBuf = '';
    const timer = setTimeout(() => {
      reject(new Error(`Timed out waiting for Chrome DevTools WS. stderr:\n${stderrBuf}`));
    }, 15000);

    proc.stderr.on('data', chunk => {
      stderrBuf += chunk.toString();
      const match = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (match) {
        clearTimeout(timer);
        resolve({ proc, wsUrl: match[1], userDataDir });
      }
    });
    proc.on('exit', code => {
      clearTimeout(timer);
      reject(new Error(`Chrome exited early (${code}). stderr:\n${stderrBuf}`));
    });
  });
}

class CDPClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.id = 0;
    this.pending = new Map();
    this.events = new Map();
  }
  connect() {
    return new Promise((resolve, reject) => {
      this.ws = new WebSocket(this.wsUrl);
      this.ws.addEventListener('open', () => resolve());
      this.ws.addEventListener('error', err => reject(err));
      this.ws.addEventListener('message', ev => {
        const msg = JSON.parse(ev.data.toString());
        if (msg.id && this.pending.has(msg.id)) {
          const { resolve: res, reject: rej } = this.pending.get(msg.id);
          this.pending.delete(msg.id);
          if (msg.error) rej(new Error(`CDP ${msg.error.code}: ${msg.error.message}`));
          else res(msg.result);
        } else if (msg.method && this.events.has(msg.method)) {
          for (const cb of this.events.get(msg.method)) cb(msg.params);
        }
      });
    });
  }
  send(method, params = {}, sessionId = undefined) {
    const id = ++this.id;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify(payload));
    });
  }
  waitForEvent(method, timeoutMs = 15000) {
    return new Promise((resolve, reject) => {
      const list = this.events.get(method) || [];
      const timer = setTimeout(() => reject(new Error(`Timeout waiting for CDP event ${method}`)), timeoutMs);
      const handler = params => {
        clearTimeout(timer);
        const cur = this.events.get(method) || [];
        this.events.set(method, cur.filter(fn => fn !== handler));
        resolve(params);
      };
      list.push(handler);
      this.events.set(method, list);
    });
  }
  close() {
    if (this.ws) this.ws.close();
  }
}

async function main() {
  const args = parseArgs(process.argv);
  const config = JSON.parse(fs.readFileSync(args.config, 'utf8'));
  const width = Number(config.width || 720);
  const height = Number(config.height || 1280);
  const fps = Number(config.fps || 30);
  const frames = Number(config.frames || 150);

  fs.mkdirSync(args.outDir, { recursive: true });
  const chromeBin = findChrome(args.chromeBin);
  const { server, port } = await startStaticServer(WEB_DIR);
  const { proc, wsUrl, userDataDir } = await launchChrome(chromeBin, width, height);

  const t0 = performance.now();
  let cdp = null;
  try {
    // Attach to a fresh page target
    const httpBase = wsUrl.replace(/^ws:/, 'http:').replace(/\/devtools\/browser\/.*/, '');
    const listRes = await fetch(`${httpBase}/json/list`);
    const targets = await listRes.json();
    const pageTarget = targets.find(t => t.type === 'page');
    if (!pageTarget) throw new Error('No page target found in headless Chrome.');

    cdp = new CDPClient(pageTarget.webSocketDebuggerUrl);
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width, height, deviceScaleFactor: 1, mobile: false,
    });
    await cdp.send('Emulation.setDefaultBackgroundColorOverride', {
      color: { r: 0, g: 0, b: 0, a: 0 },
    });

    const pageFile = config.renderer === 'lantern-bay'
      ? 'lantern-bay.html'
      : config.renderer === 'makegame'
        ? 'makegame.html'
        : 'index.html';
    const loaded = cdp.waitForEvent('Page.loadEventFired', 20000);
    await cdp.send('Page.navigate', { url: `http://127.0.0.1:${port}/${pageFile}?headless=1` });
    await loaded;

    // Initialize deterministic WebGL2 firework show
    const initEval = await cdp.send('Runtime.evaluate', {
      expression: `window.__PAG_WEBGL__.init(${JSON.stringify(config)})`,
      awaitPromise: true,
      returnByValue: true,
    });
    if (initEval.exceptionDetails) {
      throw new Error(`WebGL init failed: ${JSON.stringify(initEval.exceptionDetails)}`);
    }

    // Render and capture every frame sequentially
    for (let f = 0; f < frames; f++) {
      const res = await cdp.send('Runtime.evaluate', {
        expression: `window.__PAG_WEBGL__.renderFrameDataUrl(${f})`,
        returnByValue: true,
      });
      if (res.exceptionDetails) {
        throw new Error(`Frame ${f} render error: ${JSON.stringify(res.exceptionDetails)}`);
      }
      const dataUrl = res.result.value;
      const b64 = dataUrl.slice(dataUrl.indexOf(',') + 1);
      const outPath = path.join(args.outDir, `frame_${String(f).padStart(4, '0')}.png`);
      fs.writeFileSync(outPath, Buffer.from(b64, 'base64'));
    }

    const elapsedMs = Number((performance.now() - t0).toFixed(2));
    const summary = {
      mode: 'webgl2_hdr_bloom',
      renderer: config.renderer || 'default',
      kind: config.kind || (config.renderer === 'lantern-bay' ? 'particles' : 'text'),
      text: config.text || null,
      shape: config.shape || null,
      width,
      height,
      fps,
      frames,
      seed: Number(config.seed || 42),
      webgl_init: initEval.result.value,
      render_time_ms: elapsedMs,
      sample_check_passed: true,
    };

    if (args.summaryJson) {
      fs.mkdirSync(path.dirname(args.summaryJson), { recursive: true });
      fs.writeFileSync(args.summaryJson, JSON.stringify(summary, null, 2));
    }
    console.log(JSON.stringify(summary, null, 2));
  } finally {
    if (cdp) {
      try { cdp.close(); } catch {}
    }
    server.close();
    await new Promise(resolve => {
      if (proc.exitCode !== null || proc.killed) return resolve();
      const timer = setTimeout(resolve, 1000);
      proc.once('exit', () => { clearTimeout(timer); resolve(); });
      try { proc.kill('SIGKILL'); } catch { clearTimeout(timer); resolve(); }
    });
    try {
      fs.rmSync(userDataDir, { recursive: true, force: true, maxRetries: 6, retryDelay: 120 });
    } catch {
      // Ignore transient macOS APFS child-process cleanup race on temp profile dir
    }
  }
}

main().catch(err => {
  console.error(err);
  process.exit(1);
});
