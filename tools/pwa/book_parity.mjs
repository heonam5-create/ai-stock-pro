// 책 규칙 특징: coach.html bookFeat() 와 book_rules.py 가 같은 값을 내는지 검증
// 사용: node tools/pwa/book_parity.mjs <bars_dir> <python_dump.json>
import fs from 'fs';
const html = fs.readFileSync(new URL('../../pwa/coach.html', import.meta.url), 'utf8');
const pick = (start, end) => { const a = html.indexOf(start); const b = html.indexOf(end, a); if (a < 0 || b < 0) throw new Error('못 찾음: ' + start); return html.slice(a, b); };
const line = s => { const a = html.indexOf(s); return html.slice(a, html.indexOf('\n', a)); };
const code = ['const tanh=Math.tanh;', line('const clamp='), line('function SMA('), line('function ATR('), pick('const BOOK_N=', '/* 오늘 켜진')].join('\n') + '\nreturn {bookPrep,bookFeat};';
const { bookPrep, bookFeat } = new Function(code)();
const [dir, dump] = process.argv.slice(2);
const ref = JSON.parse(fs.readFileSync(dump, 'utf8'));
let n = 0, bad = 0, maxd = 0;
for (const [sym, rows] of Object.entries(ref)) {
  const b = JSON.parse(fs.readFileSync(`${dir}/${sym}.json`, 'utf8')).filter(x => +x[4] > 0);
  const P = b.map(x => ({ o: +x[1], h: +x[2], l: +x[3], c: +x[4], v: +x[5] || 0 }));
  const B = bookPrep(P);
  for (const [i, f] of rows) {
    const g = bookFeat(B, i); n++;
    if (!g || f == null) { if (!!g !== (f != null)) { bad++; if (bad < 5) console.log('null 불일치', sym, i, f, g); } continue; }
    const d = Math.max(...g.map((x, k) => Math.abs(x - f[k]))); maxd = Math.max(maxd, d);
    if (d > 1e-6) { bad++; if (bad < 5) console.log('값 불일치', sym, i, g.map((x, k) => [k, x, f[k]]).filter(([k, x, y]) => Math.abs(x - y) > 1e-6)); }
  }
}
console.log(`비교 ${n}개 · 불일치 ${bad} · 최대오차 ${maxd.toExponential(2)}`);
process.exit(bad ? 1 : 0);
