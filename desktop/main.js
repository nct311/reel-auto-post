// Reels Auto Poster - vỏ desktop (Electron).
// - Mở 1 cửa sổ app riêng, tự chạy server Python (boot.py) ẩn bên trong, không mở trình duyệt.
// - Đóng cửa sổ / Thoát ở khay = tắt server sạch sẽ. Mở lại = server đọc lại SQLite và chạy tiếp lịch đã lưu.
// - Icon khay: Mở app / Dừng lịch (Chạy lại lịch) / Thoát.
// - Bản cài đặt (Setup ReelsAutoPoster.exe): chương trình nằm trong thư mục cài đặt, dữ liệu (config/, data/,
//   backup/, logs/, .venv) nằm riêng ở %LOCALAPPDATA%\ReelsAutoPoster -> cài bản mới / gỡ-cài lại khi cập nhật
//   không đụng SQLite, token, cấu hình. Gỡ cài đặt (không phải cập nhật) mới xóa thư mục dữ liệu.
'use strict';
const { app, BrowserWindow, Tray, Menu, dialog, shell, nativeImage } = require('electron');
const { spawn, spawnSync, execFile } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');
const http = require('http');
const net = require('net');

const PORTABLE = !!process.env.PORTABLE_EXECUTABLE_DIR;  // ReelsAutoPoster.exe chạy thẳng, không cài
const PACKAGED = app.isPackaged;                         // bản Setup hoặc bản chạy thẳng
const INSTALLED = PACKAGED && !PORTABLE;                 // chạy từ bản cài đặt Setup
// Thư mục dữ liệu + bản chạy của code Python (bản Setup và bản chạy thẳng dùng chung 1 chỗ).
const ROOT = process.env.RAP_DESKTOP_ROOT || (PACKAGED
  ? path.join(process.env.LOCALAPPDATA || app.getPath('appData'), 'ReelsAutoPoster')
  : path.resolve(__dirname, '..'));
// Code Python đóng kèm (resources/program) - được chép sang ROOT khi là bản build mới.
const PROGRAM = PACKAGED ? path.join(process.resourcesPath, 'program') : null;
// Python 3.11 + thư viện và rclone.exe đóng kèm -> máy khác không cần cài thêm gì.
const BUNDLED_PY = PACKAGED ? path.join(process.resourcesPath, 'python', 'python.exe') : null;
const BUNDLED_BIN = PACKAGED ? path.join(process.resourcesPath, 'bin') : null;
const PROGRAM_ITEMS = ['app', 'tools', 'launcher', 'requirements.txt', 'start_app.bat', 'HUONG_DAN_CAI_DAT.md', 'boot.py'];
const USER_DATA_ITEMS = ['config', 'data', 'backup', 'exports'];   // dữ liệu chủ shop - không bao giờ bị ghi đè
const HIDDEN = process.argv.includes('--hidden');          // tự chạy cùng Windows: chỉ hiện icon khay
const ICON = path.join(__dirname, 'icon.ico');
const LOG_DIR = path.join(ROOT, 'logs');

let win = null;
let tray = null;
let server = null;          // tiến trình boot.py do app này chạy
let quitting = false;       // đang thoát theo ý người dùng
let stopped = false;        // trạng thái Dừng lịch (đọc từ server)
let port = 8765;
let trayTemplate = [];

function readPort() {
  try {
    const t = fs.readFileSync(path.join(ROOT, 'config', 'settings.yaml'), 'utf8');
    const m = t.match(/^port:\s*(\d+)/m);
    if (m) return parseInt(m[1], 10);
  } catch (_) { /* dùng mặc định */ }
  return 8765;
}
const base = () => `http://127.0.0.1:${port}`;

function logLine(msg) {
  try {
    fs.mkdirSync(LOG_DIR, { recursive: true });
    fs.appendFileSync(path.join(LOG_DIR, 'desktop.log'), `${new Date().toISOString()} ${msg}\n`);
  } catch (_) { /* bỏ qua */ }
}

function request(method, p, body, timeout = 4000) {
  return new Promise((resolve) => {
    const data = body ? Buffer.from(JSON.stringify(body)) : null;
    const req = http.request(base() + p, {
      method, timeout,
      headers: data ? { 'Content-Type': 'application/json', 'Content-Length': data.length } : {},
    }, (res) => {
      let buf = '';
      res.on('data', (c) => { buf += c; });
      res.on('end', () => {
        let json = null;
        try { json = JSON.parse(buf); } catch (_) { /* không phải JSON */ }
        resolve({ status: res.statusCode, json });
      });
    });
    req.on('timeout', () => req.destroy());
    req.on('error', () => resolve({ status: 0, json: null }));
    if (data) req.write(data);
    req.end();
  });
}

function portInUse(p) {
  return new Promise((resolve) => {
    const s = net.connect({ host: '127.0.0.1', port: p });
    s.setTimeout(500);
    s.on('connect', () => { s.destroy(); resolve(true); });
    s.on('timeout', () => { s.destroy(); resolve(false); });
    s.on('error', () => resolve(false));
  });
}

// ---------------- màn chờ ----------------
function splash(msg) {
  if (!win || win.isDestroyed()) return;
  const url = 'file://' + path.join(__dirname, 'splash.html').replace(/\\/g, '/') + '?m=' + encodeURIComponent(msg);
  if (!win.webContents.getURL().startsWith('file:')) win.loadURL(url);
  else win.webContents.executeJavaScript(`document.getElementById('m').textContent=${JSON.stringify(msg)}`).catch(() => {});
}

// ---------------- Python ----------------
function venvPython() {
  return path.join(ROOT, '.venv', 'Scripts', 'python.exe');
}
const hasBundledPy = () => !!BUNDLED_PY && fs.existsSync(BUNDLED_PY);
function pythonExe() {
  return hasBundledPy() ? BUNDLED_PY : venvPython();
}

function runHidden(cmd, args) {
  const r = spawnSync(cmd, args, { cwd: ROOT, windowsHide: true, encoding: 'utf8', timeout: 15 * 60 * 1000 });
  logLine(`RUN ${cmd} ${args.join(' ')} -> ${r.status} ${(r.stderr || '').slice(-400)}`);
  return r.status === 0;
}

async function ensurePython(reqChanged) {
  fs.mkdirSync(ROOT, { recursive: true });
  if (hasBundledPy()) {
    if (reqChanged) logLine('REQ_CHANGED dùng Python đóng kèm - thư viện đi theo bản build');
    return true;
  }
  if (fs.existsSync(venvPython())) {
    if (reqChanged) {
      splash('Bản mới cần thêm thư viện - đang cài...');
      await new Promise((r) => setTimeout(r, 300));
      runHidden(venvPython(), ['-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', 'requirements.txt']);
    }
    return true;
  }
  splash('Lần đầu chạy: đang tạo môi trường Python (1-3 phút)...');
  await new Promise((r) => setTimeout(r, 300));
  const made = runHidden('py', ['-3.11', '-m', 'venv', '.venv']) || runHidden('python', ['-m', 'venv', '.venv']);
  if (!made || !fs.existsSync(venvPython())) {
    dialog.showErrorBox('Reels Auto Poster',
      'Không tạo được môi trường Python.\nCài Python 3.11 (tích "Add to PATH") rồi mở lại app.\nXem HUONG_DAN_CAI_DAT.md.');
    return false;
  }
  splash('Đang cài thư viện (chỉ lần đầu)...');
  await new Promise((r) => setTimeout(r, 300));
  runHidden(venvPython(), ['-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', 'requirements.txt']);
  return true;
}

// ---------------- bản cài đặt: chép code mới, chuyển dữ liệu cũ, chạy cùng Windows ----------------
const exists = (p) => fs.existsSync(p);
function readVersion(dir) {
  try {
    const m = fs.readFileSync(path.join(dir, 'app', 'version.py'), 'utf8').match(/VERSION\s*=\s*"([^"]+)"/);
    return m ? m[1] : null;
  } catch (_) { return null; }
}
function cmpVer(a, b) {
  const pa = a.split('.').map((x) => parseInt(x, 10) || 0), pb = b.split('.').map((x) => parseInt(x, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) < (pb[i] || 0) ? -1 : 1;
  }
  return 0;
}

// Chép code của bản cài đặt sang ROOT (chỉ khi là bản build khác). Không đụng config/data/backup/logs/.venv.
// Nếu nút Cập nhật trong app đã cài bản MỚI HƠN bản đóng kèm thì giữ bản đó.
// Trả về true nếu requirements.txt đổi (cần pip install).
function syncProgram() {
  if (!PROGRAM || !exists(PROGRAM)) return false;
  let build = '';
  try { build = fs.readFileSync(path.join(PROGRAM, 'BUILD_ID'), 'utf8').trim(); } catch (_) { /* không có */ }
  const mark = path.join(ROOT, '.program_build');
  const cur = readVersion(ROOT), neu = readVersion(PROGRAM);
  const curBuild = exists(mark) ? fs.readFileSync(mark, 'utf8').trim() : '';
  if (cur && curBuild === build) return false;
  if (cur && neu && cmpVer(neu, cur) < 0) {
    logLine(`SYNC_SKIP bản trong máy v${cur} mới hơn bản cài đặt v${neu}`);
    return false;
  }
  const reqOld = exists(path.join(ROOT, 'requirements.txt')) ? fs.readFileSync(path.join(ROOT, 'requirements.txt'), 'utf8') : '';
  fs.mkdirSync(ROOT, { recursive: true });
  for (const item of PROGRAM_ITEMS) {
    const src = path.join(PROGRAM, item), dst = path.join(ROOT, item);
    if (!exists(src)) continue;
    fs.rmSync(dst, { recursive: true, force: true });
    fs.cpSync(src, dst, { recursive: true });
  }
  // file cấu hình mặc định: chỉ chép khi chưa có (không ghi đè cấu hình đã lưu)
  const defs = path.join(PROGRAM, 'config-defaults');
  if (exists(defs)) {
    fs.mkdirSync(path.join(ROOT, 'config'), { recursive: true });
    for (const f of fs.readdirSync(defs)) {
      if (!exists(path.join(ROOT, 'config', f))) fs.copyFileSync(path.join(defs, f), path.join(ROOT, 'config', f));
    }
  }
  fs.writeFileSync(mark, build);
  logLine(`SYNC_PROGRAM v${cur || '-'} -> v${neu} build=${build}`);
  return !!reqOld && reqOld !== fs.readFileSync(path.join(ROOT, 'requirements.txt'), 'utf8');
}

function legacyCandidates() {
  const h = os.homedir();
  return [process.env.RAP_MIGRATE_FROM, ...['Downloads', 'Desktop', 'Documents'].map((d) => path.join(h, d, 'reel-auto-post'))]
    .filter(Boolean)
    .filter((d) => path.resolve(d) !== path.resolve(ROOT)
      && exists(path.join(d, 'config', 'pages.yaml')) && exists(path.join(d, 'data', 'app.db')));
}

function readPortOf(dir) {
  try {
    const m = fs.readFileSync(path.join(dir, 'config', 'settings.yaml'), 'utf8').match(/^port:\s*(\d+)/m);
    if (m) return parseInt(m[1], 10);
  } catch (_) { /* mặc định */ }
  return 8765;
}

// Lần đầu mở bản cài đặt: chuyển dữ liệu (Page, token, cấu hình, SQLite, sao lưu) từ thư mục chạy cũ sang.
async function migrateIfFresh() {
  if (!PACKAGED) return true;
  if (exists(path.join(ROOT, 'config', 'pages.yaml')) || exists(path.join(ROOT, 'data', 'app.db'))) return true;
  const auto = process.env.RAP_MIGRATE_FROM && exists(process.env.RAP_MIGRATE_FROM);
  let src = legacyCandidates()[0] || null;
  if (!auto) {
    const buttons = src ? ['Chuyển dữ liệu này', 'Chọn thư mục khác...', 'Bắt đầu mới'] : ['Chọn thư mục dữ liệu cũ...', 'Bắt đầu mới'];
    const c = dialog.showMessageBoxSync(win, {
      type: 'question', title: 'Reels Auto Poster', buttons, defaultId: 0, cancelId: buttons.length - 1,
      message: src ? 'Tìm thấy dữ liệu của bản đang dùng:' : 'Chưa có dữ liệu trong bản cài đặt.',
      detail: (src ? src + '\n\n' : '') + 'Chuyển sang bản cài đặt: danh sách Page, token, cấu hình, lịch sử đăng (SQLite) và bản sao lưu. '
        + 'Thư mục cũ giữ nguyên, không bị xóa.',
    });
    const pick = src ? c === 1 : c === 0;
    if (c === buttons.length - 1) return true;          // Bắt đầu mới
    if (pick) {
      const r = dialog.showOpenDialogSync(win, { title: 'Chọn thư mục reel-auto-post cũ', properties: ['openDirectory'] });
      src = r && r[0];
      if (!src || !exists(path.join(src, 'config', 'pages.yaml'))) {
        dialog.showErrorBox('Reels Auto Poster', 'Thư mục này không có config\\pages.yaml - không chuyển dữ liệu.');
        return true;
      }
    }
  }
  if (!src) return true;
  // App cũ còn chạy thì SQLite có thể đang ghi dở -> yêu cầu tắt trước
  while (await portInUse(readPortOf(src))) {
    const c = dialog.showMessageBoxSync(win, {
      type: 'warning', title: 'Reels Auto Poster', buttons: ['Đã tắt, thử lại', 'Hủy'], defaultId: 0, cancelId: 1,
      message: 'App bản cũ đang chạy.', detail: 'Tắt app cũ (cửa sổ cũ hoặc start_app.bat) rồi bấm "Đã tắt, thử lại".',
    });
    if (c === 1) return false;
  }
  splash('Đang chuyển dữ liệu sang bản cài đặt...');
  fs.mkdirSync(ROOT, { recursive: true });
  for (const item of USER_DATA_ITEMS) {
    const s = path.join(src, item);
    if (exists(s)) fs.cpSync(s, path.join(ROOT, item), { recursive: true, force: false, errorOnExist: false });
  }
  logLine(`MIGRATED từ ${src}`);
  return true;
}

function autoStartOn() {
  return INSTALLED && app.getLoginItemSettings({ path: process.execPath, args: ['--hidden'] }).openAtLogin;
}
function setAutoStart(on) {
  if (!INSTALLED) return;
  app.setLoginItemSettings({ openAtLogin: on, path: process.execPath, args: ['--hidden'] });
  logLine(`AUTOSTART ${on ? 'ON' : 'OFF'}`);
}

function startServer() {
  fs.mkdirSync(LOG_DIR, { recursive: true });
  const out = fs.openSync(path.join(LOG_DIR, 'desktop_server.log'), 'a');
  // RAP_NO_BROWSER: không bao giờ mở tab trình duyệt - giao diện hiện trong cửa sổ này.
  const env = { ...process.env, RAP_NO_BROWSER: '1', RAP_DESKTOP: '1', PYTHONIOENCODING: 'utf-8' };
  if (hasBundledPy()) { env.PYTHONNOUSERSITE = '1'; delete env.PYTHONHOME; delete env.PYTHONPATH; }
  if (BUNDLED_BIN && fs.existsSync(path.join(BUNDLED_BIN, 'rclone.exe'))) {
    // gộp mọi biến Path/PATH thành 1 khóa (trùng khóa khác hoa/thường thì Windows có thể lấy nhầm bản cũ)
    const keys = Object.keys(env).filter((x) => x.toUpperCase() === 'PATH');
    const old = keys.map((x) => env[x]).filter(Boolean).join(path.delimiter);
    for (const x of keys) delete env[x];
    env.Path = BUNDLED_BIN + path.delimiter + old;   // rclone đóng kèm trước, rclone đã cài vẫn dùng được
    logLine(`RCLONE_BUNDLED ${BUNDLED_BIN} path_keys=${keys.join(',') || '-'}`);
  }
  server = spawn(pythonExe(), ['boot.py'], { cwd: ROOT, env, windowsHide: true, stdio: ['ignore', out, out] });
  logLine(`SERVER_START pid=${server.pid} root=${ROOT}`);
  server.on('exit', (code) => {
    logLine(`SERVER_EXIT code=${code}`);
    server = null;
    if (quitting) return;
    const r = dialog.showMessageBoxSync(win && !win.isDestroyed() ? win : undefined, {
      type: 'error', title: 'Reels Auto Poster', buttons: ['Mở lại', 'Thoát'], defaultId: 0,
      message: `Server của app đã dừng (mã ${code}).`,
      detail: `Xem log: ${path.join(LOG_DIR, 'desktop_server.log')} và logs\\app.log`,
    });
    if (r === 0) { startServer(); waitAndLoad(); } else { quitting = true; app.quit(); }
  });
}

function killTree(pid) {
  return new Promise((resolve) => execFile('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true }, () => resolve()));
}

async function waitAndLoad() {
  splash('Đang khởi động server...');
  for (let i = 0; i < 240; i++) {      // tối đa ~2 phút (lần đầu quét Drive / khôi phục có thể lâu)
    const r = await request('GET', '/api/status');
    if (r.status === 200) {
      stopped = !!(r.json && r.json.stopped);
      if (win && !win.isDestroyed()) win.loadURL(base() + '/');
      updateTray();
      if (process.env.RAP_DESKTOP_SELFTEST) selfTest(process.env.RAP_DESKTOP_SELFTEST);
      return;
    }
    await new Promise((res) => setTimeout(res, 500));
  }
  splash('Server không phản hồi. Xem logs\\desktop_server.log');
}

// ---------------- thoát ----------------
async function quitApp() {
  if (quitting) return;
  const r = await request('POST', '/api/app/quit', {});
  if (r.status === 409) {
    const detail = (r.json && r.json.detail) || 'Đang có bài đang đăng.';
    const c = dialog.showMessageBoxSync(win && !win.isDestroyed() ? win : undefined, {
      type: 'warning', title: 'Reels Auto Poster', buttons: ['Ở lại', 'Vẫn thoát'], defaultId: 0, cancelId: 0,
      message: detail,
      detail: 'Thoát bây giờ thì bài đang đăng sẽ được kiểm tra lại khi mở app lần sau (không đăng trùng).',
    });
    if (c === 0) return;
    await request('POST', '/api/app/quit', { force: true });
  }
  quitting = true;
  if (win && !win.isDestroyed()) win.hide();
  if (server) {
    const p = server;
    const done = await Promise.race([
      new Promise((res) => p.once('exit', () => res(true))),
      new Promise((res) => setTimeout(() => res(false), 8000)),
    ]);
    if (!done && p.pid) { logLine('SERVER_KILL sau 8 giây'); await killTree(p.pid); }
  }
  if (tray) tray.destroy();
  app.exit(0);
}

// ---------------- khay hệ thống ----------------
async function refreshStopped() {
  const r = await request('GET', '/api/status', null, 1500);
  if (r.status === 200 && r.json) stopped = !!r.json.stopped;
}

function showWin() {
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function updateTray() {
  if (!tray) return;
  tray.setToolTip(stopped ? 'Reels Auto Poster - lịch đang DỪNG' : 'Reels Auto Poster - lịch đang chạy');
  trayTemplate = [
    { label: 'Mở app', click: showWin },
    {
      label: stopped ? 'Chạy lại lịch' : 'Dừng lịch',
      click: async () => {
        const r = await request('POST', '/api/publisher/stop', { stopped: !stopped });
        if (r.status === 200 && r.json) stopped = !!r.json.stopped;
        logLine(`TRAY stopped=${stopped}`);
        updateTray();
        if (win && !win.isDestroyed() && win.webContents.getURL().startsWith(base())) win.webContents.reload();
      },
    },
    ...(INSTALLED ? [{
      label: 'Chạy cùng Windows', type: 'checkbox', checked: autoStartOn(),
      click: (mi) => { setAutoStart(mi.checked); updateTray(); },
    }] : []),
    { type: 'separator' },
    { label: 'Thoát', click: quitApp },
  ];
  tray.setContextMenu(Menu.buildFromTemplate(trayTemplate));
}

function makeTray() {
  tray = new Tray(nativeImage.createFromPath(ICON));
  tray.on('click', showWin);
  tray.on('right-click', async () => { await refreshStopped(); updateTray(); tray.popUpContextMenu(); });
  updateTray();
  setInterval(async () => { await refreshStopped(); updateTray(); }, 15000);
}

// ---------------- cửa sổ ----------------
function makeWindow() {
  win = new BrowserWindow({
    width: 1366, height: 860, minWidth: 900, minHeight: 600,
    title: 'Reels Auto Poster', icon: ICON, backgroundColor: '#F0F2F5', show: false,
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  win.setMenu(null);
  win.once('ready-to-show', () => { if (!HIDDEN) win.show(); });
  win.on('page-title-updated', (e) => { e.preventDefault(); win.setTitle('Reels Auto Poster'); });

  const local = (u) => u.startsWith(base()) || u.startsWith('file:');
  // Link ra ngoài (Facebook, Shopee...) mở bằng trình duyệt mặc định; link nội bộ mở cửa sổ con.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (local(url)) return { action: 'allow', overrideBrowserWindowOptions: { icon: ICON, autoHideMenuBar: true } };
    shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (e, url) => {
    if (!local(url)) { e.preventDefault(); shell.openExternal(url); }
  });
  // Server khởi động lại (sau Cập nhật / nút Khởi động lại): trang mất kết nối -> chờ rồi nạp lại.
  win.webContents.on('did-fail-load', (_e, code, _d, url, isMain) => {
    if (isMain && !quitting && url.startsWith(base())) setTimeout(waitAndLoad, 1000);
  });
  win.on('close', (e) => {
    if (quitting) return;
    e.preventDefault();
    quitApp();
  });
}

// ---------------- tự kiểm (chỉ khi đặt biến RAP_DESKTOP_SELFTEST=thư mục) ----------------
async function selfTest(dir) {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = [];
  await wait(6000);
  const img = await win.webContents.capturePage();
  fs.writeFileSync(path.join(dir, 'selftest_window.png'), img.toPNG());
  out.push('url=' + win.webContents.getURL());
  out.push('title=' + win.getTitle() + ' minimizable=' + win.isMinimizable() + ' maximizable=' + win.isMaximizable() + ' closable=' + win.isClosable());
  out.push('tray=' + trayTemplate.map((i) => i.label || '---').join(' | '));
  await trayTemplate[1].click(); await wait(500);
  out.push('after click: stopped=' + stopped + ' tray=' + trayTemplate[1].label);
  await trayTemplate[1].click(); await wait(500);
  out.push('after click 2: stopped=' + stopped + ' tray=' + trayTemplate[1].label);
  win.minimize(); await wait(500); trayTemplate[0].click(); await wait(500);
  out.push('Mở app: visible=' + win.isVisible() + ' minimized=' + win.isMinimized());
  out.push('installed=' + INSTALLED + ' root=' + ROOT + ' autostart=' + autoStartOn()
    + ' version=' + readVersion(ROOT) + ' build=' + (exists(path.join(ROOT, '.program_build')) ? fs.readFileSync(path.join(ROOT, '.program_build'), 'utf8') : '-'));
  fs.writeFileSync(path.join(dir, 'selftest.txt'), out.join('\n'));
  trayTemplate.find((i) => i.label === 'Thoát').click();
}

// ---------------- khởi động ----------------
if (!app.requestSingleInstanceLock()) {
  app.quit();                         // đã có 1 cửa sổ đang chạy -> đưa cửa sổ đó lên trước
} else {
  app.on('second-instance', showWin);
  app.whenReady().then(async () => {
    app.setAppUserModelId('local.reelsautoposter');
    makeWindow();
    makeTray();
    if (!HIDDEN) win.show();
    splash('Đang mở Reels Auto Poster...');
    if (!(await migrateIfFresh())) { quitting = true; app.exit(0); return; }
    let reqChanged = false;
    try { reqChanged = syncProgram(); } catch (e) {
      logLine('SYNC_ERROR ' + e.message);
      dialog.showErrorBox('Reels Auto Poster', 'Không chép được code bản mới: ' + e.message);
    }
    if (INSTALLED && !exists(path.join(ROOT, '.autostart_set'))) {   // lần đầu: bật chạy cùng Windows (tắt ở khay)
      setAutoStart(true);
      fs.writeFileSync(path.join(ROOT, '.autostart_set'), '1');
    }
    port = readPort();
    updateTray();
    if (await portInUse(port)) {
      logLine(`ATTACH port=${port} đã có server chạy sẵn (bản cũ start_app.bat?) - dùng server đó`);
    } else {
      if (!(await ensurePython(reqChanged))) { quitting = true; app.exit(1); return; }
      startServer();
    }
    waitAndLoad();
  });
  app.on('window-all-closed', () => { /* thoát do quitApp quyết định */ });
}
