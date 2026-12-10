import {initResearch} from './research.mjs';
import {decode,experimentId,selectAggregate,selectScenarios,included,allocatedCount,comparison,changeState,targetEligible,groupLabel,geometryPath,cityView,percent,number,signed,project,featureName as names} from './model.mjs';
const $=id=>document.getElementById(id);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cache=new Map(),pathCache=new WeakMap();
const state={catalog:null,city:null,data:null,grids:[],parks:[],areas:[],group:'population',policies:{entrances:'tagged_and_inferred',allocation:'area_uniform',imputation:'include_all'},left:null,right:null,mode:'access',view:null,showParks:true,showGrids:true,showFlags:true,selected:null,request:0};
const human={tagged_and_inferred:'Tagged + inferred',tagged_only:'Source-tagged only',area_uniform:'Uniform cell area',centroid_assignment:'Whole-cell centroid',include_all:'Include published imputation',exclude_200m_imputed:'Exclude 200 m imputed cells',exclude_either_imputed:'Exclude either imputation flag'};
const caseShort={A:'A · Conventional',B:'B · Confirmed high',C:'C · Possible high',X:'X · Exploratory assumption'};
const colors={served:'#3b8c81',uncertain:'#d8ad62',not:'#d4dde2',excluded:'#ecf0f2',both:'#5b9290',left:'#8672a3',right:'#d18c39',neither:'#d4dde2',unavailable:'#ecf0f2'};
async function asset(name){if(!cache.has(name))cache.set(name,fetch(new URL('./data/'+name,import.meta.url)).then(r=>{if(!r.ok)throw new Error(`Could not load ${name} (${r.status})`);return r.json();}).catch(error=>{cache.delete(name);throw error;}));return cache.get(name);}
function showError(error){$('notice').className='error';$('notice').textContent='The selected data could not be loaded. '+error.message+' Refresh to retry; results have not been substituted.';document.body.classList.remove('loading');}
function options(values,value,key,label){return values.map(v=>`<option value="${esc(v[key])}" ${v[key]===value?'selected':''}>${esc(label(v))}</option>`).join('');}
function getGroup(){return state.catalog.groups.find(g=>g.group_id===state.group);}
function aggregate(selection,group=state.group){return selectAggregate(state.data.groups,selection,state.policies,group);}
function paths(feature){if(!pathCache.has(feature))pathCache.set(feature,geometryPath(feature.geometry));return pathCache.get(feature);}

function scenarioRows(selection){return selectScenarios(state.data.scenarios,selection,state.policies);}
function renderPanel(side){
 const s=state[side],cat=state.catalog,a=aggregate(s),speed=cat.speeds.find(v=>v.speed_id===s.speed),area=cat.minimum_areas.find(v=>v.area_id===s.area),role=speed.role==='policy_aligned_reference'?'Reference speed':'Comparison speed';
 if(!a)throw new Error('Missing precomputed aggregate for '+experimentId(s));
 const lo=a.semantic_coverage_rate_lower,hi=a.semantic_coverage_rate_upper;
 return `<article class="scenario" data-side="${side}"><div class="scenario-head"><span class="scenario-label">${side==='left'?'Left · Reference selection':'Right · Comparison selection'}</span><span class="panel-badge">${esc(role)}</span></div><div class="scenario-controls">
 <label>Walking speed<select aria-label="${side} walking speed" data-panel="${side}" data-control="speed">${options(cat.speeds,s.speed,'speed_id',v=>v.kmh+' km/h')}</select></label>
 <label>Minimum area<select aria-label="${side} minimum area" data-panel="${side}" data-control="area">${options(cat.minimum_areas,s.area,'area_id',v=>v.label)}</select></label>
 <label>Cooling requirement<select aria-label="${side} cooling requirement" data-panel="${side}" data-control="case">${Object.keys(cat.case_labels).filter(c=>c!=='X'||$('exploratory').checked).map(c=>`<option value="${c}" ${s.case===c?'selected':''}>${esc(caseShort[c]??cat.case_labels[c])}</option>`).join('')}</select></label></div>
 <div class="kpi"><div class="kpi-main"><strong class="kpi-rate" id="${side}-rate">${percent(a.coverage_rate)}</strong><span class="kpi-count">${number(a.covered_count)} of ${number(a.denominator)} ${esc(getGroup().unit)} covered</span></div><div class="kpi-bound">${s.case==='A'?'Conventional coverage':'Semantic coverage bound'}<strong>${percent(lo)} – ${percent(hi)}</strong><span>${speed.kmh*1000/60*cat.minutes} m walking budget</span></div></div>
 <div class="range-wrap"><div class="range-track" aria-hidden="true"><i class="range-confirmed" style="width:${100*(lo??0)}%"></i><i class="range-possible" style="left:${100*(lo??0)}%;width:${100*((hi??0)-(lo??0))}%"></i></div><div class="range-keys"><span>Allocation bound: ${percent(a.allocation_rate_lower)}–${percent(a.allocation_rate_upper)}</span><span>Combined: ${percent(a.combined_rate_lower)}–${percent(a.combined_rate_upper)}</span></div></div>
 <div class="map-wrap"><svg id="${side}-map" class="map" role="group" aria-label="${esc(state.city.name)} ${side} interactive scenario map"><title>${esc(state.city.name)} · ${esc(area.label)} · ${speed.kmh} km/h · ${esc(caseShort[s.case])}</title></svg><div class="north">N ↑</div><div class="map-controls"><button data-zoom="in" data-side="${side}" aria-label="Zoom in ${side} map">+</button><button data-zoom="out" data-side="${side}" aria-label="Zoom out ${side} map">−</button><button data-zoom="reset" data-side="${side}" class="reset" aria-label="Reset ${side} map">Fit</button></div><div class="scale"><span id="${side}-scale-label"></span><i id="${side}-scale"></i></div></div><div class="map-legend" id="${side}-legend"></div>
 <div class="map-caption">Synchronized maps · boundaries in Web Mercator; source measurements in Lambert-93. Dashed grid overlay: source imputation flag.<br>${number(a.imputed_200m_denominator)} ${esc(a.unit)} in included 200 m imputed cells. Fixed fiscal grid origins; static entrance model.</div></article>`;
}
function render(){
 if(!state.data)return;
 try{
 $('workspace').innerHTML=renderPanel('left')+renderPanel('right');
 $('exploratory-note').hidden=state.left.case!=='X'&&state.right.case!=='X';
 const left=aggregate(state.left),right=aggregate(state.right),diff=comparison(left,right);
 $('delta-count').textContent=signed(diff.count);$('delta-count-label').textContent='covered '+getGroup().unit;$('delta-pp').textContent=signed(diff.pp);
 $('comparison-bound').textContent=`Semantic difference interval: ${signed(diff.semanticCountLower)} to ${signed(diff.semanticCountUpper)} ${getGroup().unit}. Conservative interval subtraction; not jointly sharp. Same group denominator in both panels.`;
 $('comparison-title').textContent=state.left.area!==state.right.area&&state.left.speed===state.right.speed&&state.left.case===state.right.case?'Effect of the minimum-area condition':'Change in modeled access';
 $('threshold-note').textContent=`Strictly <${state.catalog.minutes} minutes · ${human[state.policies.entrances]} · ${human[state.policies.allocation]}`;
 renderMaps();renderGroupTable();renderMatrix();renderFocus();
 if(state.selected)inspect(state.selected.type,state.selected.id,state.selected.side);
 document.querySelectorAll('.map').forEach(wireMap);
 state.research?.refresh();
 }catch(error){showError(error);}
}
function gridFill(feature,selected,other){
 const p=feature.properties,g=getGroup();
 if(!included(p,state.policies.imputation)||allocatedCount(p,g,state.policies)<=0)return colors.excluded;
 const r=selected.get(p.grid_index);
 if(state.mode==='changes'){
  const left=state.mapRows.left.get(p.grid_index),right=state.mapRows.right.get(p.grid_index);return colors[changeState(left,right)];
 }
 if(state.mode==='counts'){
  if(!r||r.served)return '#f5f8f8';
  const v=allocatedCount(p,g,state.policies),t=Math.sqrt(v/Math.max(1,state.maxCount));return `rgb(${Math.round(244-194*t)},${Math.round(243-105*t)},${Math.round(237-108*t)})`;
 }
 if(r?.served)return r.cooling_access_state==='vegetation_uncertain'&&state.currentCase!=='A'?colors.uncertain:colors.served;
 return colors.not;
}
function renderMaps(){
 state.mapRows={left:scenarioRows(state.left),right:scenarioRows(state.right)};
 state.maxCount=Math.max(1,...state.grids.map(f=>allocatedCount(f.properties,getGroup(),state.policies)));
 for(const side of ['left','right']){
  const svg=$(side+'-map'),s=state[side],rows=state.mapRows[side];state.currentCase=s.case;
  const defs=`<defs><pattern id="flags-${side}" width="${state.view[2]/70}" height="${state.view[2]/70}" patternUnits="userSpaceOnUse"><path d="M0 ${state.view[2]/70}L${state.view[2]/70} 0" stroke="#233d50" stroke-width="${state.view[2]/700}" opacity=".55"/></pattern></defs>`;
  const grid=state.showGrids?state.grids.map(f=>{
   const p=f.properties,r=rows.get(p.grid_index),count=allocatedCount(p,getGroup(),state.policies),label=`Grid ${p.grid_id}, ${r?.served?'served':'access not demonstrated'}, ${number(count)} ${getGroup().unit}`;
   const hatch=state.showFlags&&(p.imputed_200m!==false||p.imputed_1km!==false);
   return `<path class="grid-shape" d="${paths(f)}" fill="${gridFill(f,rows,null)}" data-grid="${p.grid_index}" data-side="${side}" tabindex="0" role="button" aria-label="${esc(label)}"><title>${esc(label)}</title></path>${hatch?`<path d="${paths(f)}" fill="url(#flags-${side})" pointer-events="none"/>`:''}`;
  }).join(''):'';
  const parks=state.showParks?state.parks.map(f=>{
   const p=f.properties,eligible=targetEligible(p,s,state.catalog),selected=state.selected?.type==='park'&&state.selected.id===p.destination_id;
   return `<path class="park-shape ${selected?'selected-park':''}" d="${paths(f)}" fill="${eligible?'#164f44':'#d2dcd4'}" fill-opacity="${eligible?.72:.38}" stroke-opacity="${eligible?1:.4}" data-park="${esc(p.destination_id)}" data-side="${side}" tabindex="0" role="button" aria-label="${esc(names(f))}, ${eligible?'eligible destination':'outside selected destination set'}"><title>${esc(names(f))} · ${(p.accessible_area_m2/10000).toFixed(3)} ha · high vegetation ${percent(p.high_coverage_lower)}–${percent(p.high_coverage_upper)}</title></path>`;
  }).join(''):'';
  const boundary=state.areas.filter(f=>f.properties.authority_code===state.city.city_id&&f.properties.admin_level==='municipality').map(f=>`<path class="city-shape" d="${paths(f)}"/>`).join('');
  svg.innerHTML=defs+grid+parks+boundary;
  const keys=state.mode==='changes'?[['Both','both'],['Left only','left'],['Right only','right'],['Neither','neither']]:state.mode==='counts'?[['Low uncovered count','excluded'],['High uncovered count','served']]:[['Served','served'],...(['C','X'].includes(s.case)?[['Possible only','uncertain']]:[]),['Not demonstrated','not']];
  $(side+'-legend').innerHTML=keys.map(([label,key])=>`<span class="key"><i class="swatch" style="background:${colors[key]}"></i>${label}</span>`).join('')+'<span class="key"><i class="swatch" style="background:#164f44"></i>Target park</span>';
 }
 applyView();
}
function applyView(){
 if(!state.view)return;
 for(const side of ['left','right']){
  const svg=$(side+'-map');if(!svg)continue;svg.setAttribute('viewBox',state.view.join(' '));
  const lat=(state.city.bounds4326[1]+state.city.bounds4326[3])/2;
  const rect=svg.getBoundingClientRect();const px=Math.min(rect.width||500,rect.height||500)/state.view[2];
  const maxGround=100/px*Math.cos(lat*Math.PI/180);const km=maxGround>1500?2:maxGround>700?1:maxGround>300?.5:maxGround>120?.2:.1;
  const metres=km*1000;$(side+'-scale-label').textContent=km>=1?`${km} km`:`${metres} m`;$(side+'-scale').style.width=(metres/Math.cos(lat*Math.PI/180)*px)+'px';
 }
}
function zoom(factor,center){
 const v=state.view;if(!v)return;const next=v[2]*factor,base=cityView(state.city.bounds4326)[2];if(next<base/30||next>base*5)return;
 const cx=center?.[0]??v[0]+v[2]/2,cy=center?.[1]??v[1]+v[3]/2;
 state.view=[cx+(v[0]-cx)*factor,cy+(v[1]-cy)*factor,v[2]*factor,v[3]*factor];applyView();
}
function wireMap(svg){
 let drag=null,moved=false;
 svg.addEventListener('pointerdown',e=>{if(e.button!==0)return;drag={x:e.clientX,y:e.clientY,view:[...state.view]};moved=false;svg.setPointerCapture(e.pointerId);svg.classList.add('dragging');});
 svg.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>4)moved=true;const box=svg.getBoundingClientRect(),scale=drag.view[2]/Math.min(box.width,box.height);state.view=[drag.view[0]-dx*scale,drag.view[1]-dy*scale,drag.view[2],drag.view[3]];applyView();});
 svg.addEventListener('pointerup',e=>{drag=null;svg.classList.remove('dragging');if(!moved){const hit=document.elementFromPoint(e.clientX,e.clientY);activateMapFeature(hit);}svg.releasePointerCapture(e.pointerId);});
 svg.addEventListener('pointercancel',()=>{drag=null;svg.classList.remove('dragging');});
 svg.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();activateMapFeature(e.target);}});
 svg.addEventListener('wheel',e=>{e.preventDefault();const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;const c=p.matrixTransform(svg.getScreenCTM().inverse());zoom(e.deltaY<0?.85:1.18,[c.x,c.y]);},{passive:false});
}
function activateMapFeature(el){if(el?.dataset.park){inspect('park',el.dataset.park,el.dataset.side);openGeography();}else if(el?.dataset.grid){inspect('grid',Number(el.dataset.grid),el.dataset.side);openGeography();}}
function openGeography(){if(!state.selected)return;$('geography-content').innerHTML=$('inspection').innerHTML;$('geography-dialog').showModal();}
function dl(rows){return '<dl>'+rows.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')+'</dl>';}
function inspect(type,id,side='right'){
 state.selected={type,id,side};
 if(type==='park'){
  const f=state.parks.find(f=>f.properties.destination_id===id);if(!f)return;const p=f.properties;
  const high=`${percent(p.high_coverage_lower)} – ${percent(p.high_coverage_upper)}`;
  $('inspection').innerHTML=`<p class="eyebrow">EXACT ACCESSIBLE COMPONENT</p><h3>${esc(names(f))}</h3><p>${esc(p.component_opening_status)} · ${esc(p.component_fee_status)} · ${p.minimum_1ha_eligible?'at least one hectare':'smaller than one hectare'}</p>`+dl([
  ['Accessible area',(p.accessible_area_m2/10000).toFixed(4)+' ha'],['High-vegetation bound',high],['Confirmed high area',number(p.confirmed_high_area_m2)+' m²'],['Confirmed non-high',number(p.confirmed_non_high_area_m2)+' m²'],['Valid-zero background',number(p.valid_zero_background_area_m2)+' m²'],['Source NoData',number(p.source_nodata_area_m2)+' m²'],['Unknown observations',number(p.unknown_observation_area_m2)+' m²'],['Other invalid values',number(p.other_invalid_area_m2)+' m²'],['Outside prepared raster',number(p.outside_prepared_raster_area_m2)+' m²'],['Raster coverage',percent(p.raster_coverage_fraction)],['Valid height coverage',percent(p.confirmed_height_fraction)],['Confirmed / possible high',`${p.case_B?'Yes':'No'} / ${p.case_C?'Yes':'No'}`],['Category',p.definitive_category||'Uncertain: '+p.possible_categories_json],['Entrances (all / source-tagged)',`${p.entrance_count} / ${p.observed_tagged_entrance_count}`],['Private / public height-labelled area',`${number(p.private_confirmed_height_area_m2)} / ${number(p.public_confirmed_height_area_m2)} m²`],['Selected in left / right',`${targetEligible(p,state.left,state.catalog)?'Yes':'No'} / ${targetEligible(p,state.right,state.catalog)?'Yes':'No'}`]])+
  `<p class="footnote" style="padding:0">Height labels describe source ownership encoding, not legal public access. NoData and valid-zero backgrounds retain unknown high-vegetation status. Statistics use this component’s exact area.</p><details><summary>Source attributes & geometry lineage</summary><div class="source-attributes">${Object.entries(p).filter(([k])=>k.startsWith('parent_')||['destination_id','park_id','routing_geometry_sha256','characterization_basis','parent_geometry_identical'].includes(k)).map(([k,v])=>`<div><b>${esc(k)}</b>${esc(v&&typeof v==='object'?JSON.stringify(v):v)}</div>`).join('')}</div></details>`;
 }else{
  const f=state.grids.find(f=>f.properties.grid_index===id);if(!f)return;const p=f.properties,g=getGroup(),l=state.mapRows.left.get(id),r=state.mapRows.right.get(id),den=allocatedCount(p,g,state.policies);
  $('inspection').innerHTML=`<p class="eyebrow">NATIVE GRID · MUNICIPAL FRAGMENT</p><h3>${esc(p.grid_id)}</h3>`+dl([
  ['Selected group',groupLabel(g.group_id)],['Raw whole-cell count',number(p[g.field])+' '+g.unit],['Allocated included count',number(den)+' '+g.unit],['Native cell fraction in city',percent(p.cell_fraction_in_city)],['Whole native cell inside city',p.whole_cell_in_city?'Yes':'No'],['200 m / 1 km imputed',`${p.imputed_200m??'unknown'} / ${p.imputed_1km??'unknown'}`],['Included under chosen policy',included(p,state.policies.imputation)?'Yes':'No'],['Left status',(l?.access_status??'unavailable').replaceAll('_',' ')],['Right status',(r?.access_status??'unavailable').replaceAll('_',' ')],['Left / right distance',`${number(l?.distance_m)} / ${number(r?.distance_m)} m`],['Left / right minutes',`${number(l?.distance_m/(state.catalog.speeds.find(s=>s.speed_id===state.left.speed).kmh*1000/60))} / ${number(r?.distance_m/(state.catalog.speeds.find(s=>s.speed_id===state.right.speed).kmh*1000/60))}`],['Cooling state left / right',`${l?.cooling_access_state} / ${r?.cooling_access_state}`],['Origin attachment',p.origin_attachment_status.replaceAll('_',' ')]])+`<p class="footnote" style="padding:0">The origin is fixed for this municipal cell fragment. All groups share its modeled access status. Whole-cell source counts must not be summed over clipped fragments. Longer routes can extend beyond certified preparation context.</p>`;
 }
 $('inspection').dataset.selectionType=type;
 $('map-selection-note').hidden=false;
 $('map-selection-label').textContent=type==='park'?'Selected accessible component: '+names(state.parks.find(f=>f.properties.destination_id===id)):'Selected population grid: '+state.grids.find(f=>f.properties.grid_index===id).properties.grid_id;
 document.querySelectorAll('.park-shape').forEach(el=>el.classList.toggle('selected-park',el.dataset.park===id));
}
function renderGroupTable(){
 $('group-table').innerHTML=state.catalog.groups.map(g=>{
  const l=aggregate(state.left,g.group_id),r=aggregate(state.right,g.group_id),d=comparison(l,r);
  return `<tr class="${g.group_id===state.group?'selected-group':''}"><td><button data-group="${esc(g.group_id)}">${esc(groupLabel(g.group_id))}</button><small>${esc(g.unit)}</small></td><td>${number(l.denominator)}</td><td>${percent(l.coverage_rate)}<small>${number(l.covered_count)} · ${percent(l.semantic_coverage_rate_lower)}–${percent(l.semantic_coverage_rate_upper)}</small></td><td>${percent(r.coverage_rate)}<small>${number(r.covered_count)} · ${percent(r.semantic_coverage_rate_lower)}–${percent(r.semantic_coverage_rate_upper)}</small></td><td class="${d.pp>=0?'gain':'loss'}">${signed(d.pp)} pp<small>${signed(d.count)} ${esc(g.unit)}</small></td></tr>`;
 }).join('');
}
function renderMatrix(){
 $('matrix-table').innerHTML=state.catalog.minimum_areas.map(a=>state.catalog.speeds.map(s=>`<tr><td>${esc(a.label)}</td><td>${s.kmh} km/h${s.speed_id===state.catalog.default_speed_id?'<small>Primary reference</small>':''}</td>${['A','B','C'].map(c=>{const r=aggregate({area:a.area_id,speed:s.speed_id,case:c});return `<td><button data-experiment="${a.area_id}_${s.speed_id}_${c}" aria-label="Load ${esc(a.label)} ${s.kmh} km/h case ${c} in right panel">${percent(r.coverage_rate)}</button><small>${number(r.covered_count)} ${esc(r.unit)}</small></td>`;}).join('')}</tr>`).join('')).join('');
}
function renderFocus(){
 const section=$('focus-section');section.hidden=state.city.city_id!==state.catalog.focus_city_id;
 if(section.hidden)return;
 const s=state.right,valid=state.policies.allocation==='area_uniform'&&state.policies.imputation==='include_all';
 $('focus-title').textContent=state.city.name+' · the smaller-space contribution';
 $('focus-description').textContent=`Contributions to removing the one-hectare minimum, at the right panel’s speed and cooling case, for ${groupLabel(state.group).toLowerCase()}. ${valid?'':'These displayed contributions retain baseline area allocation and imputation inclusion. '}Both overlapping catchments and a unique nearest-destination allocation are shown.`;
 const rows=state.data.contributions.filter(r=>r.city_id===state.city.city_id&&r.speed_id===s.speed&&r.case===s.case&&r.group_id===state.group&&r.entrance_scenario===state.policies.entrances).sort((a,b)=>b.nearest_destination_credit_count-a.nearest_destination_credit_count);
 $('focus-table').innerHTML=rows.length?rows.map(r=>{
  const f=state.parks.find(f=>f.properties.destination_id===r.destination_id);if(!f)return '';const p=f.properties;
  return `<tr><td><button data-inspect="${esc(r.destination_id)}">${esc(names(f))}</button><small>${esc(p.destination_id)}</small></td><td>${(p.accessible_area_m2/10000).toFixed(4)} ha</td><td>${percent(p.high_coverage_lower)}–${percent(p.high_coverage_upper)}</td><td>${number(r.nearest_destination_credit_count)}</td><td>${number(r.overlapping_newly_served_count)}</td><td>${number(r.sole_small_destination_count)}</td></tr>`;
 }).join(''):'<tr><td colspan="6">No contributing smaller destinations under this case and entrance model.</td></tr>';
}
function searchParks(){
 const q=$('park-search').value.trim().toLocaleLowerCase();
 $('park-results').innerHTML=q?state.parks.filter(f=>names(f).toLocaleLowerCase().includes(q)).slice(0,20).map(f=>`<button data-inspect="${esc(f.properties.destination_id)}">${esc(names(f))} · ${(f.properties.accessible_area_m2/10000).toFixed(4)} ha</button>`).join(''):'';
}
async function loadCity(code){
 const token=++state.request;document.body.classList.add('loading');$('notice').className='';$('notice').textContent='Loading precomputed experiments and geometry…';
 try{
  const city=state.catalog.cities.find(c=>c.city_id===code);if(!city)throw new Error('City not present in catalogue');
  const [g,s,d]=await Promise.all([asset(city.aggregate_asset),asset(city.scenario_asset),asset(city.size_difference_asset)]);if(token!==state.request)return;
  state.city=city;state.data={groups:decode(g),scenarios:decode(s),size:decode(d),contributions:state.contributions??[]};
  state.grids=state.allGrids.features.filter(f=>f.properties.city_id===code);
  const ids=new Set(city.component_ids);state.parks=state.allParks.features.filter(f=>ids.has(f.properties.destination_id));
  state.view=cityView(city.bounds4326);state.selected=null;$('map-selection-note').hidden=true;$('park-search').value='';$('park-results').innerHTML='';$('inspection').innerHTML='<p class="empty">Select an exact accessible component or grid to inspect its evidence.</p>';
  render();$('notice').textContent='';document.body.classList.remove('loading');
 }catch(error){if(token===state.request)showError(error);}
}
function download(name,rows){const blob=new Blob([JSON.stringify(rows,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
async function showMethod(){
 const dialog=$('method-dialog');dialog.showModal();$('method-content').textContent='Loading source provenance…';
 try{
  const provenance=await asset('provenance.json'),urls=new Set();
  function collect(v){if(typeof v==='string'&&/^https:\/\//.test(v))urls.add(v);else if(v&&typeof v==='object')Object.values(v).forEach(collect);}collect(provenance);
  $('method-content').innerHTML=`<p>These are precomputed geospatial experiments. No network routing or vegetation processing runs in the browser. The catalogue determines cities, speeds, size conditions and experiment assets.</p><h3>Methodological assumptions</h3><ul>${state.catalog.assumptions.map(v=>`<li>${esc(v)}</li>`).join('')}</ul><h3>Uncertainty is not a single error bar</h3><ul>${Object.entries(state.catalog.uncertainty).map(([k,v])=>`<li><b>${esc(k)}:</b> ${esc(v)}</li>`).join('')}</ul><h3>Sources & attribution</h3><p>IPR public green spaces; APUR / IGN vegetation heights (2021); INSEE fiscal population and household grids (2021); IGN administrative geography; © OpenStreetMap contributors, ODbL (2026-12-08). Source-specific licences and versions are retained in provenance.</p><ul>${[...urls].map(u=>`<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a></li>`).join('')}</ul><p><a href="./data/provenance.json" target="_blank" rel="noopener">Complete machine-readable provenance</a> · <a href="./data/bundle_manifest.json" target="_blank" rel="noopener">Checksummed data bundle</a></p><p>Display projection: Web Mercator. Areas, distances and raster intersections: Lambert-93. No external basemap is fetched. Network and entrance validation is computational; it is not a field audit.</p>`;
 }catch(error){$('method-content').textContent=error.message;}
}
function bind(){
 $('close-geography').addEventListener('click',()=>$('geography-dialog').close());
 $('view-geography').addEventListener('click',openGeography);
 $('city').addEventListener('change',e=>loadCity(e.target.value));$('group').addEventListener('change',e=>{state.group=e.target.value;render();});
 $('workspace').addEventListener('change',e=>{const side=e.target.dataset.panel,key=e.target.dataset.control;if(side&&key){state[side][key]=e.target.value;render();}});
 $('workspace').addEventListener('click',e=>{const b=e.target.closest('[data-zoom]');if(!b)return;if(b.dataset.zoom==='reset'){state.view=cityView(state.city.bounds4326);applyView();}else zoom(b.dataset.zoom==='in'?.75:1.333);});
 for(const id of ['method-button','quality-method'])$(id).addEventListener('click',showMethod);$('close-method').addEventListener('click',()=>$('method-dialog').close());
 $('policies-button').addEventListener('click',()=>{$('policies').hidden=!$('policies').hidden;$('policies-button').setAttribute('aria-expanded',String(!$('policies').hidden));});
 for(const key of ['entrances','allocation','imputation'])$(key).addEventListener('change',e=>{state.policies[key]=e.target.value;render();});
 $('exploratory').addEventListener('change',()=>{if(!$('exploratory').checked)for(const side of ['left','right'])if(state[side].case==='X')state[side].case='A';render();});
 document.querySelectorAll('[data-mode]').forEach(b=>b.addEventListener('click',()=>{state.mode=b.dataset.mode;document.querySelectorAll('[data-mode]').forEach(v=>v.setAttribute('aria-pressed',String(v===b)));render();}));
 for(const [id,key] of [['show-parks','showParks'],['show-grids','showGrids'],['show-flags','showFlags']])$(id).addEventListener('change',e=>{state[key]=e.target.checked;render();});
 $('group-table').addEventListener('click',e=>{const b=e.target.closest('[data-group]');if(b){state.group=b.dataset.group;$('group').value=state.group;render();}});
 $('matrix-table').addEventListener('click',e=>{const b=e.target.closest('[data-experiment]');if(b){const x=state.catalog.experiments.find(x=>x.experiment_id===b.dataset.experiment);state.right={area:x.area_id,speed:x.speed_id,case:x.case};render();$('workspace').scrollIntoView({behavior:'smooth',block:'start'});}});
 for(const id of ['park-results','focus-table'])$(id).addEventListener('click',e=>{const b=e.target.closest('[data-inspect]');if(b){inspect('park',b.dataset.inspect,'right');openGeography();}});
 $('park-search').addEventListener('input',searchParks);
 $('download').addEventListener('click',()=>download(state.city.city_id+'_all_groups_all_scenarios.json',{city:state.city,catalog_schema:state.catalog.schema_version,groups:state.data.groups,size_differences:state.data.size}));
 $('focus-download').addEventListener('click',()=>download(state.city.city_id+'_small_space_contributions.json',state.data.contributions.filter(r=>r.city_id===state.city.city_id)));
 window.addEventListener('resize',applyView);
}
async function locateResearchComponent({destinationId,cityId,speedId,caseId}){
 const feature=state.allParks.features.find(f=>f.properties.destination_id===destinationId);
 if(!feature)throw new Error('Research component is absent from the validated bundle');
 state.left={speed:speedId,area:'ha1',case:caseId};state.right={speed:speedId,area:'none',case:caseId};
 state.group='population';$('group').value=state.group;$('city').value=cityId;
 state.policies.allocation='area_uniform';state.policies.imputation='include_all';
 $('allocation').value=state.policies.allocation;$('imputation').value=state.policies.imputation;
 await loadCity(cityId);
 if(state.city?.city_id!==cityId)throw new Error('City data did not load');
 const points=[];function visit(coords){if(typeof coords[0]==='number')points.push(project(coords));else coords.forEach(visit);}visit(feature.geometry.coordinates);
 const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
 const minX=Math.min(...xs),maxX=Math.max(...xs),minY=Math.min(...ys),maxY=Math.max(...ys);
 const side=Math.max((maxX-minX)*2.5,(maxY-minY)*2.5,cityView(state.city.bounds4326)[2]/3);
 state.view=[(minX+maxX-side)/2,(minY+maxY-side)/2,side,side];
 state.selected={type:'park',id:destinationId,side:'right'};state.showParks=true;$('show-parks').checked=true;
 render();$('workspace').scrollIntoView({behavior:'smooth',block:'start'});
 $('map-selection-label').textContent='Located '+names(feature)+'. The maps compare at least one hectare with no minimum, using the case-study speed and cooling case. Population weights now match the contribution example.';
}

async function start(){
 try{
  const catalog=await asset('catalog.json');state.catalog=catalog;state.left={speed:catalog.default_speed_id,area:catalog.default_area_id,case:catalog.default_case};state.right={...state.left,area:catalog.minimum_areas.find(a=>a.area_id!==catalog.default_area_id).area_id};
  state.policies={entrances:catalog.baseline.entrance,allocation:catalog.baseline.allocation,imputation:catalog.baseline.imputation};
  $('city').innerHTML=options(catalog.cities,catalog.focus_city_id,'city_id',c=>c.name);$('group').innerHTML=options(catalog.groups,state.group,'group_id',g=>groupLabel(g.group_id));
  for(const key of ['entrances','allocation','imputation'])$(key).innerHTML=catalog.controls[key].map(v=>`<option value="${v}" ${v===state.policies[key]?'selected':''}>${esc(human[v]??v)}</option>`).join('');
  $('version').textContent='Validated catalogue · '+new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',year:'numeric'}).format(new Date(catalog.generated_at));
  [state.allGrids,state.allParks,{features:state.areas},state.contributions]=await Promise.all([asset(catalog.assets.population_grids),asset(catalog.assets.accessible_components),asset(catalog.assets.study_areas),asset(catalog.assets.focus_contributions).then(decode)]);
  bind();$('city').disabled=false;$('group').disabled=false;await loadCity(catalog.focus_city_id||catalog.cities[0].city_id);
  try{state.research=await initResearch({catalog,loadAsset:asset,parks:state.allParks.features,contributions:state.contributions,getPolicies:()=>({...state.policies}),onLocate:locateResearchComponent});}catch(error){$('research-error').hidden=false;$('research-error').textContent='Research findings could not be loaded: '+error.message+'. The maps and original downloads remain available.';}
 }catch(error){showError(error);}
}
start();
