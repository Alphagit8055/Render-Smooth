// UI smoke test: loads web/index.html + web/app.js in jsdom with a mocked pywebview api.
// Usage: (cd tests/web; npm i jsdom@24); python tests/web/make_boot.py; node tests/web/ui_smoke.js
const fs=require('fs'); const path=require('path'); const {JSDOM}=require('jsdom');
const ROOT=path.resolve(__dirname,'..','..');
const boot=JSON.parse(fs.readFileSync(process.env.BOOT_JSON||'/tmp/jsdomtest/boot.json','utf8'));
const html=fs.readFileSync(path.join(ROOT,'web','index.html'),'utf8');
const js=fs.readFileSync(path.join(ROOT,'web','app.js'),'utf8');
const calls=[]; const errors=[];
const api={
  bootstrap: async()=>boot, poll: async()=>[],
  run_diagnosis: async()=>{calls.push('run_diagnosis'); return {started:true}},
  sync_fix_status: async()=>{calls.push('sync'); return {started:true}},
  apply_fixes: async(k,u)=>{calls.push(['apply',k,u]); return {started:true}},
  set_theme: async(id,d)=>{calls.push(['set_theme',id,d]); return {}},
  set_boost: async(on)=>{calls.push(['boost',on]); return {on}},
  set_monitor: async(on)=>{calls.push(['pm',on]); return {on}},
  save_settings: async()=>({ok:true}), confirm_hyperv: async()=>true, open_telegram: async()=>true,
  undo_all_fixes: async()=>{calls.push('undo_all'); return {}},
};
const dom=new JSDOM(html,{runScripts:'outside-only',pretendToBeVisual:true,url:'http://127.0.0.1/index.html'});
const w=dom.window;
w.console.error=(...a)=>errors.push(a.join(' '));
w.HTMLMediaElement.prototype.play=function(){return Promise.resolve()};
w.HTMLMediaElement.prototype.pause=function(){};
w.HTMLCanvasElement.prototype.getContext=function(){return new Proxy({},{get:()=>()=>{} ,set:()=>true})};
w.pywebview={api};
w.eval(js);
const tick=(ms)=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  await tick(50);
  const d=w.document;
  const check=(name,cond)=>console.log((cond?'PASS ':'FAIL ')+name);
  check('9 theme cards', d.querySelectorAll('.theme-card').length===9);
  check('active theme highlighted', d.querySelector('.theme-card.active').dataset.theme===boot.theme_id);
  check('6 fix rows', d.querySelectorAll('.fix-row').length===6);
  check('home video src set', (d.getElementById('hero-video').getAttribute('data-src')||'').includes('video%208.mp4') || (d.getElementById('hero-video').getAttribute('data-src')||'').includes('video 8.mp4'));
  check('theme chip', d.getElementById('theme-chip').textContent.startsWith('Theme: '));
  d.querySelector('.tab[data-go=diagnose]').click();
  check('diagnose page active', d.getElementById('page-diagnose').classList.contains('active') && !d.getElementById('page-home').classList.contains('active'));
  d.getElementById('btn-run').click();
  check('run_diagnosis called', calls.includes('run_diagnosis'));
  w.pywebview.api.poll=async()=>[{type:'diag',findings:[{sev:'OK',title:'Windows',detail:'b'},{sev:'WARN',title:'Power plan',detail:'Balanced',fix:'power'}],emulators:{GameLoop:2}}];
  await tick(400);
  check('findings rendered', d.querySelectorAll('.finding').length===2);
  check('fix button present', !!d.querySelector('[data-fix=power]'));
  check('health 50%', d.getElementById('health-pct').textContent==='50%');
  d.querySelector('.tab[data-go=fixes]').click();
  const cb=d.querySelector('[data-fixkey=gpu_pref]'); cb.checked=true; cb.dispatchEvent(new w.Event('change',{bubbles:true}));
  await tick(20);
  check('apply fix called with undo=false', calls.some(c=>Array.isArray(c)&&c[0]==='apply'&&c[1][0]==='gpu_pref'&&c[2]===false));
  d.querySelector('.tab[data-go=themes]').click();
  d.querySelector('.theme-card[data-theme=void]').click();
  await tick(20);
  check('set_theme called for void', calls.some(c=>Array.isArray(c)&&c[0]==='set_theme'&&c[1]==='void'));
  check('void now active', d.querySelector('.theme-card[data-theme=void]').classList.contains('active'));
  d.querySelector('.tab[data-go=live]').click();
  d.getElementById('btn-live').click(); await tick(20);
  check('boost start called', calls.some(c=>Array.isArray(c)&&c[0]==='boost'&&c[1]===true));
  d.getElementById('btn-pm').click(); await tick(20);
  check('pm start called', calls.some(c=>Array.isArray(c)&&c[0]==='pm'&&c[1]===true));
  w.pywebview.api.poll=async()=>[{type:'log',text:'hello',ts:'10:00:00'}];
  await tick(400);
  check('log line rendered', d.getElementById('logbox').textContent.includes('hello'));
  d.querySelector('.tab[data-go=home]').click();
  check('home active', d.getElementById('page-home').classList.contains('active'));
  check('no js errors', errors.length===0);
  if(errors.length) console.log(errors.slice(0,5));
  process.exit(0);
})();
