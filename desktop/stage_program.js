// Gom code Python (không có dữ liệu / token của máy build) vào build/program để đóng kèm bản cài đặt.
'use strict';
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.join(__dirname, 'build', 'program');
const ITEMS = ['app', 'tools', 'launcher', 'requirements.txt', 'start_app.bat', 'HUONG_DAN_CAI_DAT.md', 'boot.py'];
// Cấu hình mặc định an toàn (không có token, App Secret, danh sách Page hay settings của máy build).
const CONFIG_DEFAULTS = ['categories.yaml', 'faq.yaml', 'page_tokens.example.json'];
const SKIP = (p) => /__pycache__|\.pyc$/.test(p);

fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });
for (const item of ITEMS) {
  const src = path.join(ROOT, item);
  if (!fs.existsSync(src)) throw new Error('thiếu ' + item);
  fs.cpSync(src, path.join(OUT, item), { recursive: true, filter: (p) => !SKIP(p) });
}
fs.mkdirSync(path.join(OUT, 'config-defaults'));
for (const f of CONFIG_DEFAULTS) fs.copyFileSync(path.join(ROOT, 'config', f), path.join(OUT, 'config-defaults', f));
const build = new Date().toISOString().replace(/[-:]/g, '').slice(0, 15);
fs.writeFileSync(path.join(OUT, 'BUILD_ID'), build);
// chặn lọt bí mật vào bộ cài
const bad = [];
(function walk(d) {
  for (const n of fs.readdirSync(d)) {
    const p = path.join(d, n);
    if (fs.statSync(p).isDirectory()) walk(p);
    else if (/^(page_tokens\.json|botcake_tokens\.json|via_apps\.json|meta_app_secret\.txt|settings\.yaml|pages\.yaml|app\.db.*)$/.test(n)) bad.push(p);
  }
})(OUT);
if (bad.length) throw new Error('Không được đóng gói: ' + bad.join(', '));
console.log('program staged, build ' + build);
