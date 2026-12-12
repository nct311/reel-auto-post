// Đóng kèm Python 3.11 (đã cài sẵn thư viện trong requirements.txt) và rclone.exe vào build/python, build/bin
// -> máy khác tải Setup / ReelsAutoPoster.exe về là chạy, không phải cài Python hay rclone.
// Python lấy từ bản Python gốc của .venv máy build (không chép site-packages cá nhân), thư viện cài mới bằng pip --target.
'use strict';
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..');
const OUT_PY = path.join(__dirname, 'build', 'python');
const OUT_BIN = path.join(__dirname, 'build', 'bin');

const cfg = fs.readFileSync(path.join(ROOT, '.venv', 'pyvenv.cfg'), 'utf8');
const home = (cfg.match(/^home\s*=\s*(.+)$/m) || [])[1];
if (!home || !fs.existsSync(path.join(home.trim(), 'python.exe'))) throw new Error('không thấy Python gốc trong .venv/pyvenv.cfg');
const PY_HOME = home.trim();
const ver = (cfg.match(/^version\s*=\s*(\S+)/m) || [])[1] || '';
if (!ver.startsWith('3.11.')) throw new Error('cần Python 3.11, đang là ' + ver);

// Bỏ phần không cần để chạy app: tài liệu, header, test, IDLE, tkinter, site-packages của máy build.
const SKIP_TOP = new Set(['Doc', 'Tools', 'include', 'libs', 'Scripts', 'tcl', 'NEWS.txt']);
const SKIP_LIB = new Set(['site-packages', 'test', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'lib2to3']);
const skip = (p) => {
  const rel = path.relative(PY_HOME, p).split(path.sep);
  if (rel.length === 1 && SKIP_TOP.has(rel[0])) return true;
  if (rel[0] === 'Lib' && rel.length >= 2 && SKIP_LIB.has(rel[1])) return true;
  if (rel[0] === 'DLLs' && /^(_tkinter|tcl|tk)/i.test(rel[1] || '')) return true;
  return /__pycache__/.test(p);
};

fs.rmSync(OUT_PY, { recursive: true, force: true });
fs.cpSync(PY_HOME, OUT_PY, { recursive: true, filter: (p) => !skip(p) });

const pip = spawnSync(path.join(ROOT, '.venv', 'Scripts', 'python.exe'),
  ['-m', 'pip', 'install', '-q', '--disable-pip-version-check', '--no-warn-script-location',
    '--target', path.join(OUT_PY, 'Lib', 'site-packages'), '-r', path.join(ROOT, 'requirements.txt')],
  { stdio: 'inherit' });
if (pip.status !== 0) throw new Error('pip install --target lỗi');

// thử chạy: import đủ thư viện app cần
const t = spawnSync(path.join(OUT_PY, 'python.exe'), ['-s', '-c', 'import fastapi, uvicorn, yaml, openpyxl, sqlite3, ssl, json; print("py-ok")'],
  { encoding: 'utf8', env: { SystemRoot: process.env.SystemRoot, PYTHONNOUSERSITE: '1' } });
if (!/py-ok/.test(t.stdout || '')) throw new Error('Python đóng kèm không chạy: ' + (t.stderr || '').slice(-400));

// Chromium cho đăng qua trình duyệt (Playwright): tải 1 lần vào bộ nhớ đệm của máy build rồi chép vào python/ms-playwright.
// App dùng Chrome trên máy trước, không có thì dùng Chromium này (bản cập nhật trong app không mang theo trình duyệt).
const PW_CACHE = path.join(process.env.LOCALAPPDATA || ROOT, 'rap-build-ms-playwright');
const pwi = spawnSync(path.join(OUT_PY, 'python.exe'), ['-s', '-m', 'playwright', 'install', '--no-shell', 'chromium'],
  { stdio: 'inherit', env: { ...process.env, PYTHONNOUSERSITE: '1', PLAYWRIGHT_BROWSERS_PATH: PW_CACHE } });
if (pwi.status !== 0) throw new Error('playwright install chromium lỗi');
const chromiumDirs = fs.readdirSync(PW_CACHE).filter((d) => /^chromium-\d+$/.test(d));
const want = spawnSync(path.join(OUT_PY, 'python.exe'), ['-s', '-m', 'playwright', 'install', '--dry-run', 'chromium'],
  { encoding: 'utf8', env: { ...process.env, PYTHONNOUSERSITE: '1', PLAYWRIGHT_BROWSERS_PATH: PW_CACHE } });
const m = /Install location:\s*(\S*chromium-(\d+))/.exec(want.stdout || '');
const pick = m ? 'chromium-' + m[2] : chromiumDirs.sort().pop();
if (!pick || !fs.existsSync(path.join(PW_CACHE, pick))) throw new Error('không thấy Chromium của Playwright trong ' + PW_CACHE);
fs.cpSync(path.join(PW_CACHE, pick), path.join(OUT_PY, 'ms-playwright', pick), { recursive: true });
console.log('chromium staged: ' + pick);

// rclone.exe: lấy bản đã cài trên máy build (rclone.org / winget)
fs.rmSync(OUT_BIN, { recursive: true, force: true });
fs.mkdirSync(OUT_BIN, { recursive: true });
const w = spawnSync('where', ['rclone'], { encoding: 'utf8' });
const rc = (w.stdout || '').split(/\r?\n/).map((s) => s.trim()).find((s) => /rclone\.exe$/i.test(s));
if (!rc) throw new Error('máy build chưa có rclone.exe trong PATH');
fs.copyFileSync(rc, path.join(OUT_BIN, 'rclone.exe'));

console.log('runtime staged: python ' + ver + ' from ' + PY_HOME + ', rclone from ' + rc);
