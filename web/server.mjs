#!/usr/bin/env node
// building-footprint-seg 本地查看页：只看结果与生成命令，不写库、不调集群。
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('.', import.meta.url));
const PUBLIC = join(ROOT, 'public');
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.md': 'text/markdown; charset=utf-8', '.png': 'image/png', '.geojson': 'application/geo+json' };

function safeJoin(base, rel) {
  const p = normalize(join(base, rel));
  return p.startsWith(base) ? p : null;
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  let path = url.pathname === '/' ? '/index.html' : url.pathname;
  if (path === '/SKILL.md') {
    const md = await readFile(join(ROOT, '..', 'SKILL.md'), 'utf8').catch(() => '');
    res.writeHead(200, { 'content-type': TYPES['.md'] });
    return res.end(md);
  }
  if (path === '/config.json') {
    const cfg = await readFile(join(ROOT, 'config.json'), 'utf8').catch(() => '{}');
    res.writeHead(200, { 'content-type': TYPES['.json'] });
    return res.end(cfg);
  }
  if (path === '/healthz') {
    res.writeHead(200, { 'content-type': TYPES['.json'] });
    return res.end(JSON.stringify({ ok: true, service: 'building-footprint-seg', readonly: true }));
  }
  const file = safeJoin(PUBLIC, path);
  if (!file) { res.writeHead(403); return res.end('forbidden'); }
  try {
    const buf = await readFile(file);
    res.writeHead(200, { 'content-type': TYPES[extname(file)] || 'application/octet-stream' });
    res.end(buf);
  } catch {
    res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' });
    res.end('not found');
  }
});

const port = Number(process.env.PORT || 4180);
const host = process.env.HOST || '127.0.0.1';
server.listen(port, host, () => {
  console.log(`building-footprint-seg  http://${host}:${port}`);
});
