/* AQUAFORECAST v9.1 real maps: Leaflet + OpenStreetMap tiles + real administrative boundaries (see geo.js) */
(()=>{
if(!window.L){console.warn('Leaflet missing');return}
const M={a:null,b:null},cv=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim()||'#888',
 col=v=>{const m=/var\((--[\w-]+)\)/.exec(v||'');return m?cv(m[1]):v},
 nice=s=>(s||'').replace(/\bNtr\b/,'NTR').replace(/\bSpsr\b/,'SPSR'),
 inRing=(p,r)=>{let c=false;for(let i=0,j=r.length-1;i<r.length;j=i++){const a=r[i],b=r[j];if((a[1]>p[1])!=(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])c=!c}return c},
 inGeom=(p,g)=>{const P=g.type=='Polygon'?[g.coordinates]:g.coordinates;return P.some(q=>inRing(p,q[0])&&!q.slice(1).some(h=>inRing(p,h)))},
 cid=()=>$('city').value,GE=()=>(window.GEO||{})[cid()]||{};
function mk(id){const el=$(id);if(!el)return null;
 const m=L.map(el,{zoomControl:false,zoomSnap:.5,minZoom:5,maxZoom:17,worldCopyJump:false});
 L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,className:'lf-tiles',attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors · Boundaries: LGD (GoI), DataMeet'}).addTo(m);
 m.attributionControl.setPrefix(false);
 const upd=()=>{const z=m.getZoom(),c=m.getContainer();c.classList.toggle('lf-nm',z<10);c.classList.toggle('lf-nw',z<13)};m.on('zoomend',upd);
 if(id=='lf1')m.on('mousemove',e=>{const l=$('ll');if(l)l.textContent=e.latlng.lat.toFixed(4)+'°N  '+e.latlng.lng.toFixed(4)+'°E'});
 m._g=L.layerGroup().addTo(m);m._upd=upd;return m}
function build(m,big){
 m._g.clearLayers();const g=GE(),c=CITY,ly={};m._ly=ly;m._zm={};m._rm={};m._mf=[];m._wf=[];
 const H=[c.lat,c.lon];
 if(g.d){ly.d=L.geoJSON(g.d,{style:{color:'#9bb8e0',weight:1.6,dashArray:'7 6',fillOpacity:0,opacity:.75},onEachFeature:(f,l)=>l.bindTooltip(f.properties.n+' district',{sticky:true})}).addTo(m._g)}
 if(g.m){ly.m=L.geoJSON(g.m,{style:()=>({color:'#7fa6d9',weight:1,fillColor:'#7fa6d9',fillOpacity:.05,opacity:.85}),onEachFeature:(f,l)=>{m._mf.push({f,l});
   l.bindTooltip(nice(f.properties.n)+' mandal, '+nice(f.properties.d)+' district',{sticky:true})}}).addTo(m._g);
   const lab=L.layerGroup().addTo(m._g);ly.ml=lab;m._mf.forEach(o=>{lab.addLayer(L.marker(o.l.getBounds().getCenter(),{interactive:false,icon:L.divIcon({className:'lf-ml',html:nice(o.f.properties.n),iconSize:[0,0]})}))})}
 if(g.w){ly.w=L.geoJSON(g.w,{style:{color:'#b8a4ff',weight:1,fillColor:'#b8a4ff',fillOpacity:.03,opacity:.7},onEachFeature:(f,l)=>{m._wf.push({f,l});l.bindTooltip('Ward '+f.properties.n,{sticky:true})}}).addTo(m._g);
   const wl=L.layerGroup().addTo(m._g);ly.wl=wl;m._wf.forEach(o=>wl.addLayer(L.marker(o.l.getBounds().getCenter(),{interactive:false,icon:L.divIcon({className:'lf-wl',html:'W'+o.f.properties.n,iconSize:[0,0]})})))}
 // which boundary polygon holds each zone
 Z.forEach(z=>{const p=[z.lon,z.lat];z._mi=m._mf.findIndex(o=>inGeom(p,o.f.geometry));z._wi=m._wf.findIndex(o=>inGeom(p,o.f.geometry))});
 m._fl=[];c.rs.forEach(r=>m._fl.push(L.polyline([[r.lat,r.lon],H],{className:'lf-flow',color:'#38bdf8',weight:2.2,opacity:.8,interactive:false}).addTo(m._g)));
 Z.forEach(z=>m._fl.push(L.polyline([H,[z.lat,z.lon]],{className:'lf-flow',color:'#38bdf8',weight:1.6,opacity:.75,interactive:false}).addTo(m._g)));
 L.circleMarker(H,{radius:6,color:'#06101f',weight:2,fillColor:'#fff',fillOpacity:1}).bindTooltip('Supply hub (schematic: city centre)',{permanent:false}).addTo(m._g);
 c.rs.forEach(r=>{const mk=L.circleMarker([r.lat,r.lon],{radius:Math.max(6,Math.min(12,Math.sqrt(r.cap/1000)*.55)),weight:2,color:'#fff',fillOpacity:.95}).addTo(m._g);
   mk.bindTooltip('',{permanent:true,direction:'top',offset:[0,-6],className:'lf-rl'});m._rm[r.n]=mk});
 Z.forEach(z=>{const rd=Math.round(26+Math.sqrt(z.pop)*1.3),ic=L.divIcon({className:'',html:'<div class="zm" style="width:'+rd+'px;height:'+rd+'px">'+z.k+'</div>',iconSize:[rd,rd],iconAnchor:[rd/2,rd/2]});
   const mk=L.marker([z.lat,z.lon],{icon:ic,keyboard:true,title:'Zone '+z.k+' · '+z.n,zIndexOffset:500}).addTo(m._g);
   mk.bindTooltip('',{permanent:true,direction:'bottom',offset:[0,rd/2-4],className:'lf-zl'});mk.on('click',()=>{sel=z.k;drOpen=1;R(true)});m._zm[z.k]=mk});
 if(m._rb)m._rb.remove();const RB=L.Control.extend({options:{position:'topright'},onAdd(){const d=L.DomUtil.create('div','lf-rain');d.id='rb'+(big?1:2);return d}});m._rb=new RB().addTo(m);
 if(m._lg)m._lg.remove();const LG=L.Control.extend({options:{position:'bottomleft'},onAdd(){const d=L.DomUtil.create('div','lf-leg');d.innerHTML='<i style="background:#34d399"></i>stable<i style="background:#fbbf24"></i>watch<i style="background:#fb923c"></i>high risk<i style="background:#f43f5e"></i>critical';return d}});m._lg=new LG().addTo(m);
 m._fit=0;fit(m);m._upd()}
function fit(m,all){const c=CITY,pts=[[c.lat,c.lon]].concat(Z.map(z=>[z.lat,z.lon]));if(all)c.rs.forEach(r=>pts.push([r.lat,r.lon]));
 const sz=m.getSize();if(!sz.x||!sz.y)return;m.fitBounds(L.latLngBounds(pts),{padding:[36,36],maxZoom:all?12:13,animate:false});m._fit=1;m._upd()}
function chips(){const el=$('lfc');if(!el||!M.a)return;const ly=M.a._ly,h=[];
 const on=(k)=>M.a._g.hasLayer(ly[k]);
 [['d','Districts'],['m','Mandals'],['w','Wards']].forEach(([k,n])=>{if(ly[k])h.push('<button class="chip'+(on(k)?' on':'')+'" onclick="lfTog(\''+k+'\')">'+n+'</button>')});
 h.push('<button class="chip" onclick="lfAll()">⤢ Show all water sources</button>');
 const gz=GE().zin;el.innerHTML='<span class="sub">Boundaries</span>'+h.join('')+'<span class="sub" style="margin-left:auto">Zone positions use real coordinates; zone areas are not official boundaries. Supply links are schematic.</span>'}
window.lfTog=k=>{[M.a,M.b].forEach(m=>{if(!m)return;const ly=m._ly,ks=k=='m'?['m','ml']:k=='w'?['w','wl']:[k];ks.forEach(x=>{if(!ly[x])return;m._g.hasLayer(ly[x])?m._g.removeLayer(ly[x]):m._g.addLayer(ly[x])})});chips()};
window.lfAll=()=>{if(M.a)fit(M.a,true)};
const vis=id=>{const e=$(id);return !!(e&&e.clientWidth>0&&e.clientHeight>0)};
window.lfCity=()=>{if(!(typeof CITY!=='undefined'&&CITY))return;if(!M.a&&vis('lf1'))M.a=mk('lf1');if(!M.b&&vis('lf2'))M.b=mk('lf2');if(M.a)build(M.a,1);if(M.b)build(M.b,0);chips()};
window.lfSize=()=>{let nb=0;if(!M.a&&vis('lf1')){M.a=mk('lf1');build(M.a,1);nb=1}if(!M.b&&vis('lf2')){M.b=mk('lf2');build(M.b,0);nb=1}
 [M.a,M.b].forEach(m=>{if(!m)return;m.invalidateSize();if(!m._fit)fit(m)});if(nb){chips();lfRender(sim(P))}};
window.lfRender=s=>{if(!(typeof CITY!=='undefined'&&CITY))return;const lay=$('lay')?$('lay').value:'r',t=T,c=CITY;
 const zc={};
 Z.forEach(z=>{const d=zd(z,s,t),sx=st(d);zc[z.k]={d,sx,fill:lay=='r'?col(COL[sx]):lay=='d'?'rgba(59,158,255,'+(.35+z.sh*2.2).toFixed(2)+')':z.gw<-9?cv('--o'):z.gw<-6?cv('--a'):cv('--g'),rank:lay=='r'?sx:lay=='d'?z.sh:-z.gw}});
 const sp=Math.max(.4,s.s[t]/S0),lc=v=>v>60?cv('--g'):v>35?cv('--a'):v>20?cv('--o'):cv('--r');
 [M.a,M.b].forEach(m=>{if(!m||!m._zm)return;
  Z.forEach(z=>{const o=zc[z.k],mk=m._zm[z.k],e=mk.getElement();if(e){const b=e.firstChild;b.style.background=o.fill;b.style.color='#04101f';b.classList.toggle('sel',z.k==sel)}
   mk.setTooltipContent(z.n+' · '+(o.d>200?'stable':o.d.toFixed(0)+'d'));mk.setZIndexOffset(z.k==sel?900:500)});
  c.rs.forEach(r=>{const v=rlv(r,s),k=m._rm[r.n];if(!k)return;k.setStyle({fillColor:lc(v)});k.setTooltipContent(r.n.split(' (')[0].replace(' Reservoir','')+' '+v.toFixed(0)+'%'+(r.km>25?' · '+r.km.toFixed(0)+' km':''))});
  m._fl.forEach(p=>{const e=p.getElement();if(e)e.style.animationDuration=(1.4/sp).toFixed(2)+'s'});
  const paint=(arr,key,base)=>arr.forEach((o,i)=>{const zs=Z.filter(z=>z[key]===i);if(!zs.length){o.l.setStyle({fillColor:'#7fa6d9',fillOpacity:base});return}
   const w=zs.reduce((a,z)=>zc[z.k].rank>zc[a.k].rank?z:a,zs[0]);o.l.setStyle({fillColor:zc[w.k].fill,fillOpacity:.42,weight:1.6,color:'#cfe3ff'});o.l.setTooltipContent((o.f.properties.d?nice(o.f.properties.n)+' mandal, '+nice(o.f.properties.d)+' district':'Ward '+o.f.properties.n)+'<br>Zone '+zs.map(z=>z.k+' '+z.n).join(', '))});
  paint(m._mf,'_mi',.05);paint(m._wf,'_wi',.03);
  const rb=m._rb&&m._rb.getContainer();if(rb)rb.innerHTML='🌧 Rain '+(P.rain*100).toFixed(0)+'% vs normal'})};
window.mz=k=>{const m=M.a;if(!m)return;if(!k)fit(m);else k<1?m.zoomIn():m.zoomOut()};
window.bindMap=()=>{};window._lfM=M;
addEventListener('resize',()=>setTimeout(()=>window.lfSize&&lfSize(),250));
if((typeof CITY!=='undefined'&&CITY)){lfCity();lfRender(sim(P))}
})();
