const D=window.WT,T=window.UI,NS="http://www.w3.org/2000/svg",NW=%NW%,NH=%NH%;
const svg=document.querySelector(".stage svg"),g=document.getElementById("g"),nav=document.querySelector("nav"),side=document.querySelector("aside");
let view=null,step=0,timer=null,vb={x:0,y:0,w:1000,h:600};
const el=(t,a={},p)=>{const e=document.createElementNS(NS,t);for(const k in a)e.setAttribute(k,a[k]);p&&p.appendChild(e);return e};
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const setVB=()=>svg.setAttribute("viewBox",`${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
function fit(){const ns=view.nodes,p=50;const x0=Math.min(...ns.map(n=>n.x))-NW/2-p,x1=Math.max(...ns.map(n=>n.x))+NW/2+p,
 y0=Math.min(...ns.map(n=>n.y))-NH/2-p,y1=Math.max(...ns.map(n=>n.y))+NH/2+p;
 const r=svg.clientWidth/svg.clientHeight||1.6;let w=x1-x0,h=y1-y0;if(w/h<r){const nw=h*r;vb={x:x0-(nw-w)/2,y:y0,w:nw,h}}else{const nh=w/r;vb={x:x0,y:y0-(nh-h)/2,w,h:nh}}setVB()}
function clip(a,b){const dx=b.x-a.x,dy=b.y-a.y,s=Math.min(Math.abs((NW/2+4)/(dx||1e-9)),Math.abs((NH/2+4)/(dy||1e-9)));return{x:b.x-dx*s,y:b.y-dy*s}}
function wrap(t,max){const L=[];let l="";for(const x of t.split(" ")){if((l+" "+x).trim().length>max){L.push(l.trim());l=x}else l+=" "+x}L.push(l.trim());return L.slice(0,2)}
function draw(){g.replaceChildren();const by=Object.fromEntries(view.nodes.map(n=>[n.id,n]));svg.style.setProperty("--c",view.color);
 const seen=new Set(view.tour.slice(0,step+1).map(s=>s.node)),cur=view.tour[step].node,prev=step>0?view.tour[step-1].node:null;
 for(const e of view.edges||[]){const a=by[e.from],b=by[e.to],s=clip(b,a),t=clip(a,b);
  const live=e.to===cur&&(e.from===prev||seen.has(e.from))||e.from===cur&&seen.has(e.to)&&e.to===prev;
  const q=el("g",{class:"edge"+(live?" flow":seen.has(e.from)&&seen.has(e.to)?" seen":"")},g);
  el("line",{x1:s.x,y1:s.y,x2:t.x,y2:t.y,"marker-end":"url(#arr)"},q);if(e.label){const m=el("text",{x:(s.x+t.x)/2,y:(s.y+t.y)/2-5,"text-anchor":"middle"},q);m.textContent=e.label}}
 for(const n of view.nodes){const tr=`translate(${n.x-NW/2}px,${n.y-NH/2}px)`;
  const q=el("g",{class:"node"+(seen.has(n.id)?" seen":"")+(n.id===cur?" on":""),tabindex:0,role:"button","data-node-id":n.id},g);
  q.style.transform=tr;q.style.setProperty("--t",tr);
  el("rect",{class:"box",width:NW,height:NH,rx:7},q);el("rect",{class:"bar",width:4,height:NH-14,x:0,y:7,rx:2},q);
  const t=el("text",{x:14,y:24},q);t.textContent=n.title;
  wrap(n.sub||"",30).forEach((l,i)=>{const s=el("text",{class:"s",x:14,y:42+i*13},q);s.textContent=l});
  const go=()=>{const i=view.tour.findIndex(s=>s.node===n.id);if(i>=0){stop();step=i;render()}};
  q.addEventListener("click",go);q.addEventListener("keydown",ev=>{if(ev.key==="Enter"||ev.key===" "){ev.preventDefault();go()}})}}
function panel(){const s=view.tour[step],n=view.nodes.find(x=>x.id===s.node);
 let h=`<div class="tour"><button data-a="prev">${T.prev}</button><button data-a="play">${timer?T.pause:T.play}</button><button data-a="next">${T.next}</button><span>${T.step} ${step+1}/${view.tour.length}</span></div>`;
 h+=`<p class="tourtext">${esc(s.text)}</p><div><h4>${esc(n.title)}</h4><p class="sub">${esc(n.sub||"")}</p></div>`;
 if(n.files.length)h+=`<div class="files">${n.files.map(f=>`<a href="${esc(f.url)}" target="_blank" rel="noreferrer">${esc(f.label)} ↗</a>`).join("")}</div>`;
 side.innerHTML=h;side.querySelectorAll("button").forEach(b=>b.onclick=()=>act(b.dataset.a))}
function stop(){clearInterval(timer);timer=null}
function act(a){if(a==="fit")return fit();if(a==="play"){if(timer){stop();return panel()}if(step===view.tour.length-1)step=0;else step++;render();
  timer=setInterval(()=>{if(step>=view.tour.length-1){stop();return panel()}step++;render()},2600);return panel()}
 stop();step=Math.max(0,Math.min(view.tour.length-1,step+(a==="next"?1:-1)));render()}
function render(){draw();panel();nav.querySelectorAll("button").forEach(b=>b.setAttribute("aria-pressed",b.dataset.v===view.id))}
function show(id){stop();view=D.find(v=>v.id===id);step=0;render();fit()}
D.forEach((v,i)=>{const b=document.createElement("button");b.dataset.v=v.id;b.style.setProperty("--c",v.color);b.textContent=v.label;b.onclick=()=>show(v.id);nav.appendChild(b)});
svg.addEventListener("dblclick",e=>{if(!e.target.closest(".node"))fit()});
svg.addEventListener("wheel",e=>{if(!e.ctrlKey&&!e.metaKey)return;e.preventDefault();const k=e.deltaY>0?1.12:0.89,r=svg.getBoundingClientRect(),px=vb.x+(e.clientX-r.left)/r.width*vb.w,py=vb.y+(e.clientY-r.top)/r.height*vb.h;
 vb={x:px-(px-vb.x)*k,y:py-(py-vb.y)*k,w:vb.w*k,h:vb.h*k};setVB()},{passive:false});
let drag=null;svg.addEventListener("pointerdown",e=>{if(e.target.closest(".node"))return;drag={x:e.clientX,y:e.clientY,vb:{...vb}};svg.setPointerCapture(e.pointerId)});
svg.addEventListener("pointermove",e=>{if(!drag)return;const r=svg.getBoundingClientRect();vb.x=drag.vb.x-(e.clientX-drag.x)/r.width*vb.w;vb.y=drag.vb.y-(e.clientY-drag.y)/r.height*vb.h;setVB()});
svg.addEventListener("pointerup",()=>drag=null);
document.addEventListener("keydown",e=>{if(e.target.closest("input"))return;
 if(e.key==="ArrowRight")act("next");else if(e.key==="ArrowLeft")act("prev");});
addEventListener("resize",fit);show(D[0].id);
