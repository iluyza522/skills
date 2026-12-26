// Standalone 3D pose viewer. Keep all source key poses untouched.
function mountMotion(host, clips) {
  if (!host || !clips?.length) return;
  const sides = ['R','L'], weapon = ['guard','tip','pommel'];
  const sheath = ['scabbardMouth','scabbardEnd'];
  const palms = sides.map(s=>'palm'+s);
  const armKeys = sides.flatMap(s=>['shoulder','elbow','wrist','palm'].map(k=>k+s));
  const joints = ['pelvis','chest','neck','head', ...sides.flatMap(s =>
    ['hip','knee','ankle','toe','heel','shoulder','elbow','wrist'].map(k => k+s))];
  const visible = [...joints,...palms,...weapon,...sheath,'nose'];
  const valid = v => Array.isArray(v) && v.length===3 && v.every(Number.isFinite);
  const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
  const mul=(x,s)=>x.map(u=>u*s), add=(x,y)=>x.map((u,i)=>u+y[i]);
  const sub=(x,y)=>x.map((u,i)=>u-y[i]), mix=(x,y,t)=>add(x,mul(sub(y,x),t));
  const dot=(x,y)=>x.reduce((a,u,i)=>a+u*y[i],0), len=x=>Math.hypot(...x);
  const unit=x=>mul(x,1/Math.max(len(x),1e-9)), reject=(x,n)=>sub(x,mul(n,dot(x,n)));
  const cross=([x,y,z],[a,b,c])=>[y*c-z*b,z*a-x*c,x*b-y*a];
  const perp=n=>unit(reject(Math.abs(n[1])<.8?[0,1,0]:[0,0,1],n));
  const segment=(p,k,l)=>sub(p[l],p[k]);
  const direction=v=>len(v)>1e-9 && Number.isFinite(len(v));
  function validPalms(keys) {
    const have='palmR' in keys[0].p;
    return keys.every(({p})=>sides.every(s=>have
      ? valid(p['palm'+s]) && direction(segment(p,'shoulder'+s,'elbow'+s))
        && direction(segment(p,'elbow'+s,'wrist'+s)) && direction(segment(p,'wrist'+s,'palm'+s))
      : !('palm'+s in p)));
  }
  function validSword(keys) {
    const first=keys[0].p, edged='edge' in first;
    if(!('tip' in first)) return keys.every(({p})=>!['edge',...weapon].some(n=>n in p));
    return keys.every(({p})=>{
      if(!weapon.every(n=>valid(p[n])) || ('edge' in p)!==edged) return false;
      const axis=segment(p,'guard','tip');
      return direction(axis) && (!edged || valid(p.edge) && direction(p.edge)
        && Math.abs(dot(unit(axis),unit(p.edge)))<=.005);
    });
  }
  function validExtras({frames,keyframes=[]}){
    const first=frames[0].p, samples=new Set(frames.map(row=>row.f));
    return Array.isArray(keyframes) && keyframes.every((m,i)=>samples.has(m?.f)
      && (!i || m.f>keyframes[i-1].f) && typeof m.name==='string' && m.name.trim())
      && frames.every(({p})=>('nose' in first?valid(p.nose)&&direction(segment(p,'head','nose')):!('nose' in p))
        && ('scabbardMouth' in first?sheath.every(k=>valid(p[k]))&&direction(segment(p,...sheath))
          :!sheath.some(k=>k in p)));
  }
  const good = c => c && Number.isFinite(c.fps) && c.fps>0 && Array.isArray(c.frames)
    && (!('referenceView' in c) || (Array.isArray(c.referenceView) && c.referenceView.length===2
      && c.referenceView.every(Number.isFinite) && Math.abs(c.referenceView[0])<=360 && Math.abs(c.referenceView[1])<=90))
    && c.frames.length>=2 && c.frames.every((k,i)=>k?.p && Number.isSafeInteger(k.f)
      && k.f>=0 && (!i || k.f>c.frames[i-1].f) && joints.every(n=>valid(k.p[n])))
    && validPalms(c.frames) && validSword(c.frames) && validExtras(c);
  const items = clips.filter(good);
  if (!items.length) {host.textContent='暂无可播放的姿势。请核对三维关节、武器、帧号和帧率。';return}
  function swing(a,b,t) {
    a=unit(a); b=unit(b);
    const c=clamp(dot(a,b),-1,1), angle=Math.acos(c)*t, tangent=reject(b,a);
    if (c>.9999) return unit(mix(a,b,t));
    return add(mul(a,Math.cos(angle)),mul(len(tangent)<1e-7?perp(a):unit(tangent),Math.sin(angle)));
  }
  // Measure signed roll about the moving axis relative to the swing plane's
  // normal. Match swing's fallback plane and take +pi for exact half-turn ties.
  function bladeEdge(a,b,axis,t) {
    const u=unit(segment(a,'guard','tip')), v=unit(segment(b,'guard','tip'));
    const normal=cross(u,v), ref=len(normal)<1e-7?unit(cross(u,perp(u))):unit(normal);
    const basis=n=>unit(reject(ref,n));
    const angle=(n,e,s=basis(n))=>Math.atan2(dot(e,cross(n,s)),dot(e,s));
    const start=angle(u,unit(a.edge)), delta=angle(v,unit(b.edge))-start;
    const step=Math.atan2(Math.sin(delta),Math.cos(delta));
    const roll=start+t*(Math.abs(step+Math.PI)<1e-12?Math.PI:step), side=basis(axis);
    return add(mul(side,Math.cos(roll)),mul(cross(axis,side),Math.sin(roll)));
  }
  function blendOffset(x,y,t) {
    return mul(swing(x,y,t),len(x)*(1-t)+len(y)*t);
  }
  // Clip a blade inside its sheath only when both axes and the tip agree.
  // A crossing in projection alone says nothing about contact.
  function exposed(p){
    if(!p.scabbardMouth)return 1;
    const shaft=segment(p,...sheath), axis=unit(shaft), blade=segment(p,'guard','tip');
    const toTip=segment(p,'scabbardMouth','tip'), depth=dot(toTip,axis);
    if(depth<=0 || depth>len(shaft)+.002 || dot(unit(blade),axis)<.9999 ||
       len(reject(toTip,axis))>.01 || len(reject(toTip,unit(blade)))>.01)return 1;
    return clamp(1-depth/len(blade),0,1);
  }
  // The handle fixes the palm, not the wrist. Interpolate the offset in
  // sword coordinates when roll is known, in world space for axis-only clips.
  function wristOffset(a,b,s,axis,edge,t) {
    const v=q=>segment(q,'palm'+s,'wrist'+s);
    if (!edge) return blendOffset(v(a),v(b),t);
    function basis(z,e) {
      const x=unit(reject(unit(e),z));
      return [x,cross(z,x),z];
    }
    const local=q=>basis(unit(segment(q,'guard','tip')),q.edge).map(n=>dot(v(q),n));
    const delta=blendOffset(local(a),local(b),t);
    return basis(axis,edge).map((n,i)=>mul(n,delta[i])).reduce(add);
  }
  // Two-bone reach with a bend plane guided by the two neighbouring poses.
  function bend(p,k,j,l,a,b,t,steer=[0,0,0]) {
    const axis=segment(p,k,l), d=len(axis), n=unit(axis);
    if (d<1e-8) return;
    const pole=q=>unit(reject(segment(q,k,j),unit(segment(q,k,l))));
    const hint=reject(add(swing(pole(a),pole(b),t),steer),n);
    const u=len(segment(a,k,j)), v=len(segment(a,j,l));
    const along=clamp((u*u+d*d-v*v)/(2*d),-u,u);
    p[j]=add(add(p[k],mul(n,along)),mul(len(hint)<1e-6?perp(n):unit(hint),Math.sqrt(Math.max(0,u*u-along*along))));
  }
  function sample(keys,f) {
    const i=keys.findIndex(x=>x.f>=f);
    if (i<0) return keys.at(-1).p;
    if (!i || keys[i].f===f) return keys[i].p;
    const a=keys[i-1].p,b=keys[i].p,dt=keys[i].f-keys[i-1].f,t=(f-keys[i-1].f)/dt;
    const p=Object.fromEntries(joints.map(k=>[k,mix(a[k],b[k],t)]));
    // Monotone cubic pelvis arc. Do not smooth across a direction change.
    p.pelvis=p.pelvis.map((z,n)=>{
      const slope=j=>(keys[j].p.pelvis[n]-keys[j-1].p.pelvis[n])/(keys[j].f-keys[j-1].f);
      const s=slope(i), tangent=u=>s*u>0?2*s*u/(s+u):0;
      const start=i>1?tangent(slope(i-1)):s, end=i+1<keys.length?tangent(slope(i+1)):s;
      return z+t*(1-t)*dt*((1-t)*(start-s)-t*(end-s));
    });
    function offset(k,l){
      const v=segment(a,k,l);
      return mul(swing(v,segment(b,k,l),t),len(v));
    }
    for(const [k,l] of [['pelvis','chest'],['chest','neck'],['neck','head']])
      p[l]=add(p[k],offset(k,l));
    if(a.nose)p.nose=add(p.head,offset('head','nose'));
    const elbows={};
    for(const s of sides){
      p['hip'+s]=add(p.pelvis,offset('pelvis','hip'+s));
      p['shoulder'+s]=add(p.chest,offset('chest','shoulder'+s));
      // Take the hand around the shoulder on large overhead reaches.
      const start=segment(a,'shoulder'+s,'wrist'+s),end=segment(b,'shoulder'+s,'wrist'+s);
      const arc=Math.max(0,-dot(unit(start),unit(end)))*Math.sin(Math.PI*t);
      const forward=unit(cross(segment(p,'pelvis','chest'),offset('shoulderL','shoulderR')));
      const outside=unit(offset('chest','shoulder'+s));
      const back=dot(forward,add(unit(start),unit(end)))<0;
      const around=add(mul(forward,back?-.6:.6),mul(outside,.45));
      elbows[s]=mul(outside,1.7*arc);
      p['wrist'+s]=add(p['wrist'+s],mul(around,Math.min(len(start),len(end))*arc));
      if(a.palmR) {
        const hand=q=>segment(q,'wrist'+s,'palm'+s);
        p['palm'+s]=add(p['wrist'+s],blendOffset(hand(a),hand(b),t));
      }
      const T='toe'+s,H='heel'+s;
      const anchor=Math.max(a[T][1],b[T][1])<=Math.max(a[H][1],b[H][1])?T:H;
      for(const k of [anchor===T?H:T,'ankle'+s]) p[k]=add(p[anchor],offset(anchor,k));
      const lift=Math.min(0,p[T][1],p[H][1]);
      for(const k of [T,H,'ankle'+s]) p[k][1]-=lift;
      bend(p,'hip'+s,'knee'+s,'ankle'+s,a,b,t);
    }
    if(a.tip){
      const axis=unit(offset('guard','tip')), grips=[];
      if(a.edge) p.edge=bladeEdge(a,b,axis,t);
      p.guard=mix(a.guard,b.guard,t);
      for(const s of sides){
        const w=(a.palmR?'palm':'wrist')+s, x=segment(a,'guard',w), y=segment(b,'guard',w);
        const atHilt=(q,v)=>len(add(v,mul(unit(segment(q,'guard','tip')),len(v))))<.003
          && len(v)<=len(segment(q,'guard','pommel'))+.001;
        if(atHilt(a,x)&&atHilt(b,y)&&Math.abs(len(x)-len(y))<.003){
          const d=a.palmR?len(x)*(1-t)+len(y)*t:len(x);
          grips.push([s,d,a.palmR?wristOffset(a,b,s,axis,p.edge,t):null]);
        }
      }
      // Shift the rigid grip minimally into the reachable spheres of both arms.
      if(grips.length&&!a.palmR) p.guard=mul(grips.map(([s,d])=>add(p['wrist'+s],mul(axis,d))).reduce(add),1/grips.length);
      for(let pass=0;pass<8;pass++) for(const [s,d,delta] of grips){
        const sh='shoulder'+s,e='elbow'+s,w='wrist'+s;
        const palm=sub(p.guard,mul(axis,d));
        const v=sub(delta?add(palm,delta):palm,p[sh]);
        const reach=len(segment(a,sh,e))+len(segment(a,e,w));
        if(len(v)>reach) p.guard=sub(p.guard,mul(unit(v),len(v)-reach));
      }
      p.tip=add(p.guard,mul(axis,len(segment(a,'guard','tip'))));
      p.pommel=sub(p.guard,mul(axis,len(segment(a,'guard','pommel'))));
      for(const [s,d,delta] of grips){
        const center=sub(p.guard,mul(axis,d));
        if(delta) p['palm'+s]=center;
        p['wrist'+s]=delta?add(center,delta):center;
      }
    }
    if(a.scabbardMouth){
      const shaft=offset(...sheath);
      p.scabbardMouth=mix(a.scabbardMouth,b.scabbardMouth,t);
      p.scabbardEnd=add(p.scabbardMouth,shaft);
      // Follow the scabbard only while the palm is on its axis at both samples.
      if(a.palmR)for(const s of sides){
        const palm='palm'+s,wrist='wrist'+s;
        const grip=q=>{
          const v=segment(q,'scabbardMouth',palm), axis=segment(q,...sheath);
          const d=dot(v,unit(axis));
          return d>=0 && d<=len(axis) && len(reject(v,unit(axis)))<.003?d:null;
        };
        const x=grip(a), y=grip(b);
        if(x==null || y==null || Math.abs(x-y)>=.003)continue;
        p[palm]=add(p.scabbardMouth,mul(unit(shaft),x*(1-t)+y*t));
        p[wrist]=add(p[palm],blendOffset(segment(a,palm,wrist),segment(b,palm,wrist),t));
      }
    }
    for(const s of sides) bend(p,'shoulder'+s,'elbow'+s,'wrist'+s,a,b,t,elbows[s]);
    return p;
  }

  const root=document.createElement('div');
  root.className='cmr-p';
  root.innerHTML=`<style>
  .cmr-p{font:14px/1.5 "Segoe UI","Microsoft Yahei",sans-serif;letter-spacing:0;display:block;min-width:0;color:#19394a;background:#fffdf6;border:1px solid #cedad1;border-radius:10px;overflow:hidden;container-type:inline-size;text-align:left}
  .cmr-p *{box-sizing:border-box}
  .cmr-p .mp-line{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
  .cmr-p .mp-bar{padding:12px 16px;background:#133545;color:white;justify-content:space-between}
  .cmr-p select,.cmr-p button{font:inherit;letter-spacing:normal;width:auto;line-height:1.3;min-height:34px;appearance:auto;color:#16394b;border:1px solid #bbcdc5;border-radius:5px;padding:6px 12px;background:#fffdf6;cursor:pointer;margin:0}
  .cmr-p .mp-bar select{max-width:min(82cqw,340px)}
  .cmr-p button:hover,.cmr-p button[data-play]{color:white;border-color:#06796c;background:#06796c}
  .cmr-p input{margin:0;accent-color:#087b70;padding:0;width:auto;height:auto}
  .cmr-p canvas{width:100%;height:clamp(262px,48cqw,490px);touch-action:none;display:block;cursor:grab;background:radial-gradient(#fffef9,#f4f1e7)}
  .cmr-p canvas:active{cursor:grabbing}
  .cmr-p .mp-body{padding:12px 16px 15px;border-top:1px solid #ccd9ce}
  .cmr-p input[type=range]{width:100%;cursor:pointer;height:22px}
  .cmr-p .mp-time{font-variant-numeric:tabular-nums;color:#0b766a;font-weight:bold;margin-left:auto}
  .cmr-p .mp-keys{margin:6px 0 12px;max-height:160px;overflow:auto;padding:3px}
  .cmr-p .mp-keys button{font:600 13px "Segoe UI",sans-serif;padding:4px 9px;min-height:28px;max-width:100%;overflow-wrap:anywhere}
  .cmr-p .mp-keys button[aria-current=true]{background:#d1ede4;color:#085346;border-color:#0d8778}
  .cmr-p .mp-checks{gap:6px 14px}
  .cmr-p label{display:inline-flex;align-items:center;gap:5px;cursor:pointer;font-size:14px;color:#344e55;margin:0}
  .cmr-p .mp-proj{font-size:13px;font-variant-numeric:tabular-nums;font-weight:600;margin-top:10px;color:#175467}
  .cmr-p .mp-proj span{display:inline-block;margin-right:1em}
  .cmr-p .mp-proj span+span{color:#56706c;font-weight:400}
  .cmr-p .mp-audit{border-left:3px solid #b87328;background:#fff4dc;color:#683e15;padding:9px 12px;margin-top:10px;font-size:13px;line-height:1.6;overflow-wrap:anywhere;max-height:185px;overflow:auto}
  .cmr-p .mp-audit button{font-size:13px;padding:4px 7px;margin-right:8px;vertical-align:middle}
  .cmr-p .mp-audit>div,.cmr-p .mp-audit section>div{margin-top:6px}
  .cmr-p .mp-audit[data-paired]{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 20px;max-height:none}
  .cmr-p .mp-audit[data-paired]>section{max-height:185px;overflow:auto}
  @container(max-width:700px){.cmr-p .mp-audit[data-paired]{grid-template-columns:minmax(0,1fr)}}
  .cmr-p .mp-audit .mp-track button{max-width:100%;margin-right:4px}
  .cmr-p .mp-track>div{display:flex;flex-wrap:wrap;align-items:center;gap:2px 12px}
  .cmr-p .mp-track>div>span{max-width:100%}
  .cmr-p .mp-audit ul{margin:5px 0 0;padding-inline-start:1.5em}
  .cmr-p .mp-audit li{padding:0}
  .cmr-p .mp-audit[data-clear]{background:#edf7f3;border-color:#328e80;color:#205548}
  .cmr-p .mp-note{color:#56706c;font-size:13px;margin-top:10px}
  @container(max-width:560px){.cmr-p .mp-body,.cmr-p .mp-bar{padding:10px}.cmr-p .mp-line{gap:6px}.cmr-p button,.cmr-p select{font-size:13px;padding:6px 8px}.cmr-p .mp-time{width:100%;margin:2px 0}.cmr-p .mp-checks{gap:8px}}
  </style>
  <div class="mp-line mp-bar"><select data-clip aria-label="动作片段"></select><span>三维姿势预演　·　拖动旋转</span></div>
  <canvas aria-label="三维角色动作预演"></canvas>
  <div class="mp-body"><div class="mp-line">
  <button type="button" data-prev>上一帧</button><button type="button" data-play>播放</button><button type="button" data-next>下一帧</button>
  <select aria-label="播放速度" data-rate><option value=".25">0.25×</option><option value=".5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option></select>
  <select aria-label="观察方向" data-view></select><button type="button" data-reference hidden>参考视角</button><span class="mp-time"></span></div>
  <input type="range" step="1" aria-label="当前帧"><div class="mp-line mp-keys"></div>
  <div class="mp-line mp-checks"></div><div class="mp-proj" hidden><span></span><span>比例只反映投影缩短，遮挡需另看。</span></div><div class="mp-audit" hidden></div><div class="mp-note"></div></div>`;
  host.replaceChildren(root);
  const $=s=>root.querySelector(s), canvas=$('canvas'), g=canvas.getContext('2d');
  const slider=$('input[type=range]'), selector=$('[data-clip]'), angles=$('[data-view]'), play=$('[data-play]');
  const cams=[['右前',64,8],['正面',0,0],['右侧',90,0],['背面',180,0],['右后',135,5],['俯视',90,90],
              ['左前',-54,14],['左侧',-90,0],['左后',-135,5]];
  for (const [label] of cams) angles.add(new Option(label));
  const custom=new Option('自由视角');custom.disabled=true;angles.add(custom);
  const refButton=$('[data-reference]');
  items.forEach((c,i)=>selector.add(new Option(c.name||'片段 '+(i+1))));
  const check={};
  for (const [k,label] of Object.entries({loop:'循环',chain:'顺序播放',trace:'轨迹',bones:'骨架',arms:'手臂特写',feet:'接地',center:'骨盆',lock:'居中跟随'})){
    const l=document.createElement('label'), input=check[k]=document.createElement('input');
    input.type='checkbox';input.checked=['loop','bones','feet','center'].includes(k);
    l.append(input,label);if(k!=='chain'||items.length>1)$('.mp-checks').append(l);
    input.onchange=()=>{fit(); draw()};
  }
  const note='青绿色为角色右侧，蓝色为左侧。帧间由关键姿势估算，接地按脚尖和脚跟高度判读。'+
    (items.length>1?'顺序播放直接切换片段，未补转场。':'')+
    (items.length!==clips.length?'部分片段数据不完整，已跳过。':'');

  let clip, keys, first, last, cursor, playing=false, prev, grab, az=64, el=8, seq=[];
  const shortcuts=new Map();
  let active;
  let W,H,full,turn;
  const navy='#15374a', ivory='#fffdf6', mint='#00917e', steel='#49636c';
  function fit(){
    W=canvas.clientWidth;H=canvas.clientHeight;
    if(!W||!H) return;
    const ratio=Math.min(window.devicePixelRatio||1,2);
    canvas.width=W*ratio;canvas.height=H*ratio;g.setTransform(ratio,0,0,ratio,0,0);
    const rad=Math.PI/180,s=Math.sin(az*rad),c=Math.cos(az*rad),u=Math.sin(el*rad),v=Math.cos(el*rad);
    turn=([x,y,z])=>[x*s-z*c,(x*c+z*s)*u-y*v,(x*c+z*s)*v+y*u];
    full=framing([...seq,...keys.map(k=>k.p)],[...visible,'floor']);
  }
  function framing(samples,names){
    let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
    for(const p of samples){
      const o=origin(p);
      for(const k of names){
        const a=k==='floor'?[p.pelvis[0],0,p.pelvis[2]]:p[k]; if(!a) continue;
        const [x,y]=turn(sub(a,o));
        x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);
      }
    }
    const K=Math.min((W-32)/(x1-x0+.36),(H-48)/(y1-y0+.34));
    return {K, ox:W/2-K*(x0+x1)/2, oy:H/2-K*(y0+y1)/2};
  }
  const origin=p=>check.lock.checked?[p.pelvis[0],0,p.pelvis[2]]:[0,0,0];
  function draw(){
    if(!W||!H) return;
    const f=Math.round(cursor),p=sample(keys,cursor),o=origin(p);
    const focus=check.arms.checked;
    const {K,ox,oy}=focus?framing([p],armKeys):full;
    const report=$('.mp-proj');
    report.hidden=!focus||!p.palmR;
    if(!report.hidden){
      const projection=s=>{
        const v=segment(p,'elbow'+s,'wrist'+s),[x,y]=turn(v);
        return direction(v)?Math.round(100*Math.hypot(x,y)/len(v))+'%':'未知';
      };
      report.firstChild.textContent='前臂投影长 / 实长　右 '+projection('R')+'　左 '+projection('L');
    }else report.firstChild.textContent='';
    slider.value=f;$('.mp-time').textContent='F'+f+' / '+last+'　'+((cursor-first)/clip.fps).toFixed(2)+' s';
    if(active!==shortcuts.get(cursor)){
      active?.removeAttribute('aria-current');
      active=shortcuts.get(cursor);
      active?.setAttribute('aria-current','true');
    }
    const tr=(point,center=o)=>{const [x,y,d]=turn(sub(point,center));return [x*K+ox,y*K+oy,d]};
    const points=Object.fromEntries(visible.filter(k=>p[k]).map(k=>[k,tr(p[k])]));
    const line=(a,b,w,color)=>{g.beginPath();g.moveTo(a[0],a[1]);g.lineTo(b[0],b[1]);g.strokeStyle=color;g.lineWidth=w;g.stroke()};
    const circle=(a,r,color)=>{g.beginPath();g.arc(a[0],a[1],Math.max(.6,r),0,Math.PI*2);g.fillStyle=color;g.fill()};
    g.clearRect(0,0,W,H);g.lineCap='round';
    const x=Math.round(p.pelvis[0]),z=Math.round(p.pelvis[2]),span=5;
    for(let j=-span;j<=span;j+=.25) {
      const color=j%1?'#508f8326':'#588a7e53';
      line(tr([x+j,0,z-span]),tr([x+j,0,z+span]),1,color);
      line(tr([x-span,0,z+j]),tr([x+span,0,z+j]),1,color);
    }
    if(check.trace.checked) for(const k of p.tip?['pelvis','tip']:['pelvis','wristR','wristL']){
      let before;
      for(const a of seq){
        const now=tr(a[k],origin(a));
        if(before)line(before,now,1.8,k==='pelvis'?'#ca5547a6':k==='tip'?'#b07923bd':'#008a8099');
        before=now;
      }
    }
    const queue=[];
    function bone(from,to,r,tone){
      const a=points[from],b=points[to],w=r*K;
      queue.push([(a[2]+b[2])/2,()=>{
        line(a,b,w+1.8,navy);line(a,b,w,tone);line(a,b,w*.26,'#ffffff35');
      }]);
    }
    bone('pelvis','chest',.205,'#83a9a6');bone('hipL','hipR',.14,'#507381');
    bone('shoulderR','shoulderL',.124,'#7ea4ac');bone('chest','neck',.102,'#7ea4ac');bone('neck','head',.074,'#7ea4ac');
    queue.push([points.head[2]+.04,()=>{
      circle(points.head,K*.118,navy);circle(points.head,K*.109,'#c2d8d1');
      if(points.nose){
        if(points.nose[2]>points.head[2]-.04)circle(points.nose,K*.017,navy);
      }else if(Math.cos(az*Math.PI/180)>-.55)circle(tr(add(p.head,[.09,0,0])),K*.017,navy);
    }]);
    for(const s of sides){
      for(const [a,b,w] of [['shoulder','elbow',.083],['elbow','wrist',.063],['hip','knee',.127],['knee','ankle',.087],['heel','ankle',.064],['heel','toe',.047]])
        bone(a+s,b+s,w,s==='R'?mint:'#437caa');
      if(p.palmR) bone('wrist'+s,'palm'+s,.056,s==='R'?mint:'#437caa');
    }
    if(p.scabbardMouth){
      const a=points.scabbardMouth,b=points.scabbardEnd;
      const [x,y]=sub(b,a), n=unit([-y,x,0]);
      const w=K*.055;
      queue.push([(a[2]+b[2])/2,()=>{
        line(a,b,w+1.8,navy);line(a,b,w,'#53476b');
        line(add(a,mul(n,w*.18)),add(b,mul(n,w*.18)),w*.31,'#897bac');
        circle(b,w*.44,'#b37842');
      }]);
      queue.push([a[2]+.001,()=>{
        const l=add(a,mul(n,w*.48)),r=sub(a,mul(n,w*.48));
        line(l,r,w*.49,navy);line(l,r,w*.36,'#d19b57');
      }]);
    }
    if(p.tip){
      bone('guard','pommel',.033,'#936831');
      const a=points.guard,t=exposed(p),b=mix(a,points.tip,t),depth=(a[2]+b[2])/2;
      if(p.edge){
        const edge=unit(reject(unit(p.edge),unit(segment(p,'guard','tip'))));
        const base=w=>tr(add(p.guard,mul(edge,w)));
        const w=p.scabbardMouth ? .022 : .047, spine=base(-w), sharp=base(w);
        if(t>0)queue.push([depth,()=>{
          const end=mix(sharp,points.tip,t), back=mix(spine,points.tip,t);
          g.beginPath();g.moveTo(spine[0],spine[1]);g.lineTo(back[0],back[1]);
          g.lineTo(end[0],end[1]);g.lineTo(sharp[0],sharp[1]);g.closePath();
          g.fillStyle='#e5eeea';g.fill();g.strokeStyle=steel;g.lineWidth=1.6;g.stroke();
          line(sharp,end,2.6,'#dc8815');
        }]);
        const half=p.scabbardMouth ? .066 : .11;
        queue.push([a[2],()=>line(base(-half),base(half),K*.025,'#936831')]);
      } else if(t>0)queue.push([depth,()=>line(a,b,Math.max(2,K*.016),steel)]);
    }
    queue.sort((a,b)=>a[0]-b[0]).forEach(([,fn])=>fn());
    if(check.bones.checked&&!focus){
      for(const list of [['pelvis','chest','neck'],...sides.flatMap(s=>[
        ['chest','shoulder'+s,'elbow'+s,'wrist'+s,...(p.palmR?['palm'+s]:[])],['pelvis','hip'+s,'knee'+s,'ankle'+s]])]){
        list.forEach((k,i)=>{if(i)line(points[list[i-1]],points[k],1.5,'#ffffffb9')});
        for(const k of list){circle(points[k],K*.024,navy);circle(points[k],K*.014,ivory)}
      }
    }
    if(check.bones.checked&&focus){
      // X-ray overlay. Keep the arm paths legible even if a hand hides its elbow.
      const depth=s=>points['elbow'+s][2]+points['wrist'+s][2];
      for(const s of [...sides].sort((a,b)=>depth(a)-depth(b))){
        const chain=armKeys.filter(k=>k.endsWith(s)&&points[k]).map(k=>points[k]);
        const color=s==='R'?'#006c59':'#214981';
        for(const [w,c] of [[6,ivory],[3,color]])
          chain.slice(1).forEach((pt,i)=>line(chain[i],pt,w,c));
        for(const pt of chain.slice(0,3)){circle(pt,6,color);circle(pt,3.5,ivory)}
        if(chain[3]){
          g.save();g.translate(chain[3][0],chain[3][1]);g.rotate(Math.PI/4);
          g.fillStyle=ivory;g.fillRect(-6,-6,12,12);g.fillStyle=color;g.fillRect(-4,-4,8,8);g.restore();
        }
      }
    }
    if(check.center.checked)circle(points.pelvis,K*.032,'#dd5431');
    g.font='600 13px Segoe UI, Microsoft Yahei, sans-serif';
    const caption=(text,y,color)=>{
      if(focus){g.strokeStyle=ivory;g.lineWidth=3.5;g.lineJoin='round';g.strokeText(text,13,y)}
      g.fillStyle=color;g.fillText(text,13,y);
    };
    const pose=clip.keyframes?.some(k=>k.f===cursor)?'指定关键帧':
      keys.some(k=>k.f===cursor)?'原始采样':'帧间估算';
    caption('F'+f+'   /   '+clip.fps+' fps   ·   '+pose,21,navy);
    if(check.feet.checked){
      const hits=[];
      for(const s of sides){
        const feet=['toe'+s,'heel'+s].filter(k=>p[k][1]<=.003);
        if(feet.length)hits.push(s==='R'?'右脚':'左脚');
        for(const k of feet){circle(points[k],5,ivory);circle(points[k],3.6,mint)}
      }
      caption(hits.length?hits.join('、')+'接地':'双脚离地',H-11,'#116a60');
    }
  }
  function referenceView(){
    [az,el]=clip.referenceView;
    custom.text=Number(az.toFixed(2))+'° / '+Number(el.toFixed(2))+'°';
    angles.selectedIndex=cams.length;
  }
  refButton.onclick=()=>{if(clip.referenceView){referenceView();fit();draw()}};
  function trackIssues(rows,frames){
    const runs=[], tails=new Map();
    for(const {f,from,goal,status} of rows){
      if(status==='met'){tails.delete(goal);continue}
      const prev=tails.get(goal);
      // Keep a fixed drift anchor or adjacent rate windows. Split on gaps,
      // missing samples and changes in status, even for interleaved goals.
      if(prev && prev.status===status && f===prev.end+1 && frames.has(f)===frames.has(prev.end)
        && (from===prev.from || (prev.from!=null && from===prev.end && frames.has(from)===frames.has(prev.from)))){
        prev.end=f;
      }else{
        const run={f,from,end:f,goal,status};
        runs.push(run);tails.set(goal,run);
      }
    }
    return runs.sort((a,b)=>a.f-b.f);
  }
  function showChecks(){
    const box=$('.mp-audit'), rows=clip.checks||[], tracks=clip.tracks||[];
    const paired=rows.length>0&&tracks.length>0;
    box.toggleAttribute('data-paired',paired);
    box.replaceChildren();box.hidden=!rows.length&&!tracks.length;
    if(box.hidden)return;
    const issues=new Map(), frames=new Set(keys.map(k=>k.f));
    for(const {status,f,goal} of rows){
      if(status==='met')continue;
      const id=status+'-'+f;
      if(!issues.has(id))issues.set(id,{f,status,goals:[]});
      issues.get(id).goals.push(goal);
    }
    const runs=trackIssues(tracks,frames);
    box.toggleAttribute('data-clear',!issues.size&&!runs.length);
    const poses=paired?document.createElement('section'):box;
    if(paired)box.append(poses);
    if(rows.length)poses.textContent=issues.size?'姿势对照 · 参考视角':'参考视角下已满足选定的姿势关系，实际遮挡需看成品。';
    for(const {f,status,goals} of issues.values()){
      const line=document.createElement('div');
      if(frames.has(f)){
        const b=document.createElement('button');
        b.type='button';b.textContent='查看 F'+f;
        b.onclick=()=>{referenceView();fit();seek(f)};
        line.append(b);
      }else line.append('F'+f+' 缺少采样　');
      line.append(status==='revise'?'以下设计目标尚未达到':'以下关系缺少证据');
      const list=document.createElement('ul');
      for(const goal of goals){
        const item=document.createElement('li');item.textContent=goal;list.append(item);
      }
      line.append(list);
      poses.append(line);
    }
    if(tracks.length){
      const panel=document.createElement('section');
      panel.className='mp-track';
      panel.textContent=runs.length?'轨迹对照 · '+runs.length+' 处待查':'所查采样均满足轨迹条件，帧间仍需复看。';
      for(const {f,from,end,goal,status} of runs){
        const line=document.createElement('div'), range=document.createElement('span');
        if(from!=null)range.append('F'+from+(frames.has(from)?'':' 缺少采样')+' → ');
        if(frames.has(f)){
          const b=document.createElement('button');
          b.type='button';b.dataset.track=f;b.textContent='定位 F'+f;
          b.onclick=()=>seek(f);
          range.append(b);
        }else range.append('F'+f);
        if(end!==f)range.append('至 F'+end);
        if(!frames.has(f))range.append(' 缺少采样');
        const message=document.createElement('span');
        message.textContent=(status==='revise'?'偏离 · ':'缺少证据 · ')+goal;
        line.append(range,message);
        panel.append(line);
      }
      box.append(panel);
    }
    box.scrollTop=0;
  }
  function load(index) {
    selector.selectedIndex=index;clip=items[index];keys=clip.frames;
    refButton.hidden=!clip.referenceView;
    if(clip.referenceView) referenceView();
    else if(custom.text!=='自由视角'){
      custom.text='自由视角';angles.selectedIndex=0;[,az,el]=cams[0];
    }
    const p=keys[0].p;
    const grip=p.palmR?'手臂特写中，骨架圆点表示关节，菱形表示掌心。':
      p.tip?'没有独立掌心数据，腕点近似握点。':'没有独立掌心数据。';
    $('.mp-note').textContent=(p.edge?'金线 · 刃口。':p.tip?'仅示剑轴，刃向未知。':'')+
      (p.scabbardMouth?'紫色为刀鞘，铜环标出鞘口。':'')+grip+note;
    first=keys[0].f;last=keys.at(-1).f;cursor=first;slider.min=first;slider.max=last;
    const count=Math.min(140,Math.max(30,last-first));
    seq=Array.from({length:count+1},(_,i)=>sample(keys,first+(last-first)*i/count));
    const marks=$('.mp-keys');marks.replaceChildren();shortcuts.clear();
    const named=clip.keyframes?.length;
    (named?clip.keyframes:keys).forEach((key,i)=>{
      if(!named && i%Math.ceil(keys.length/16)&&i!==keys.length-1)return;
      const b=document.createElement('button');b.type='button';b.value=key.f;b.textContent='F'+key.f;
      if(named)b.append('　'+key.name);
      shortcuts.set(key.f,b);
      b.onclick=()=>seek(key.f);marks.append(b);
    });
    showChecks();fit();draw();
  }
  let token;
  function pause(){playing=false;play.textContent='播放';cancelAnimationFrame(token)}
  function seek(value){pause();cursor=clamp(value,first,last);draw()}
  function tick(time){
    if(!playing||!root.isConnected)return;
    cursor+=Math.min(100,Math.max(0,time-prev))*.001*clip.fps*+$('[data-rate]').value;prev=time;
    if(cursor>=last){
      if(check.chain.checked&&selector.selectedIndex+1<items.length)load(selector.selectedIndex+1);
      else if(!check.loop.checked){seek(last);return}
      else if(check.chain.checked)load(0);
      else cursor=first;
    }
    draw();token=requestAnimationFrame(tick);
  }
  play.onclick=()=>{
    if(playing){pause();return}
    if(cursor>=last)cursor=first;
    playing=true;play.textContent='暂停';prev=performance.now();token=requestAnimationFrame(tick);
  };
  slider.oninput=()=>seek(+slider.value);
  $('[data-prev]').onclick=()=>seek(Math.round(cursor)-1);
  $('[data-next]').onclick=()=>seek(Math.round(cursor)+1);
  selector.onchange=()=>{pause();load(selector.selectedIndex)};
  angles.onchange=()=>{custom.text='自由视角';[,az,el]=cams[angles.selectedIndex];fit();draw()};
  canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);grab=[e.clientX,e.clientY,az,el]};
  canvas.onpointermove=e=>{
    if (!grab)return;
    custom.text='自由视角';
    az=(grab[2]+(e.clientX-grab[0])*.7+3600)%360;el=clamp(grab[3]+(e.clientY-grab[1])*.55,clip.referenceView?-90:-20,90);
    angles.selectedIndex=cams.length;fit();draw();
  };
  canvas.onpointerup=canvas.onlostpointercapture=canvas.onpointercancel=()=>grab=null;
  load(0);
  const observer=new ResizeObserver(()=>{fit();draw()});observer.observe(canvas);
  return ()=>{pause();observer.disconnect();root.remove()};
}
