const fs=require('fs');const vm=require('vm');const ctx={module:{}};vm.createContext(ctx);
vm.runInContext(fs.readFileSync(__dirname+'/old.js','utf8')+'\n'+fs.readFileSync(__dirname+'/new.js','utf8')+'\nthis.OUT=BEATS;',ctx);
const B=ctx.OUT;fs.writeFileSync(__dirname+'/beats.json',JSON.stringify(B.map(b=>b.tts?{say:b.say,tts:b.tts}:{say:b.say,dur:b.dur})));
const prev=fs.existsSync(__dirname+'/dur_real.json')?JSON.parse(fs.readFileSync(__dirname+'/dur_real.json')):null;
fs.writeFileSync(__dirname+'/dur.json',JSON.stringify(B.map((b,i)=>prev?prev[i]:(b.dur||Math.max(3,(b.tts||'').length*0.105)))));
console.log(B.length,'beats',B.reduce((a,b)=>a+(b.tts||'').length,0),'chars; ids',B.filter(b=>b.id).map(b=>b.id+':'+B.indexOf(b)).join(' '));
