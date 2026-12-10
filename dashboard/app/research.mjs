import {decode,percent,number,signed,groupLabel,featureName} from './model.mjs';
import {coolingComparison,populationBreakdown,sizeComparison,classificationSummary,equityComparison,smallSpaceContributions,componentBounds,formatPercentagePoints} from './research-model.mjs';
const $=id=>document.getElementById(id);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const palette={A:'#326c95',B:'#086f65',C:'#c37723',confirmed:'#086f65',uncertain:'#c37723',conventional:'#326c95',none:'#cbd6db'};
const caseNames={A:'Conventional',B:'Confirmed high potential',C:'Possible high potential'};
const pp=formatPercentagePoints;
const signedPP=v=>formatPercentagePoints(v,{signed:true});
const policyNames={tagged_and_inferred:'tagged + inferred entrances',tagged_only:'source-tagged entrances only',area_uniform:'uniform cell-area allocation',centroid_assignment:'whole-cell centroid allocation',include_all:'published imputed counts included',exclude_200m_imputed:'200 m imputed cells excluded',exclude_either_imputed:'either imputation flag excluded'};
function rowAttributes(row){return Object.entries({city:row.city_id,speed:row.speed_id,area:row.area_id,case:row.case,group:row.group_id,entrances:row.entrance_scenario,allocation:row.allocation,imputation:row.imputation,count:row.covered_count,denominator:row.denominator,rate:row.coverage_rate}).map(([k,v])=>`data-${k}="${esc(v)}"`).join(' ');}
function bar(row,label,{muted=false,detail='',type='coverage'}={}){
 const width=Math.max(0,Math.min(100,100*(row.coverage_rate??0)));
 return `<div class="finding-bar" data-metric="${type}" ${rowAttributes(row)}><span class="bar-caption">${esc(label)}</span><div class="finding-bar-track" aria-hidden="true"><i style="width:${width}%;background:${palette[row.case]};opacity:${muted?.4:1}"></i></div><div class="bar-value"><strong>${percent(row.coverage_rate)}</strong><span>${number(row.covered_count)} / ${number(row.denominator)} ${esc(row.unit)}</span>${detail?`<span class="bar-detail">${esc(detail)}</span>`:''}</div></div>`;
}
function stack(parts,total,{id,unit='components'}={}){
 return `<div class="research-stack" role="img" aria-label="${esc(parts.map(p=>p.label+': '+number(p.count)+' '+unit).join('; '))}" ${id?`id="${esc(id)}"`:''}>${parts.map(p=>{const fraction=total>0?p.count/total:0;return `<span style="width:${100*fraction}%;background:${p.color??palette[p.key]}" title="${esc(p.label)}: ${number(p.count)} ${unit}">${fraction>=.13?percent(fraction):''}</span>`;}).join('')}</div><div class="stack-labels">${parts.map(p=>`<div class="stack-label" data-part="${esc(p.key)}" data-count="${p.count}" data-rate="${total>0?p.count/total:''}"><span class="stack-line" style="background:${p.color??palette[p.key]}"></span><b>${esc(p.label)}</b><strong>${number(p.count)} ${unit} · ${total>0?percent(p.count/total):'undefined rate'}</strong></div>`).join('')}</div>`;
}
export async function initResearch({catalog,loadAsset,parks,contributions,getPolicies,onLocate}){
 const context=await loadAsset('research_context.json');
 const assets=await Promise.all(catalog.cities.map(async c=>[c.city_id,decode(await loadAsset(c.aggregate_asset))]));
 const byCity=new Map(assets),parkById=new Map(parks.map(p=>[p.properties.destination_id,p]));
 const baseline={entrances:catalog.baseline.entrance,allocation:catalog.baseline.allocation,imputation:catalog.baseline.imputation};
 const defaultCity=catalog.cities.some(c=>c.city_id===catalog.focus_city_id)?catalog.focus_city_id:catalog.cities[0].city_id;
 const selections={cooling:{speed:catalog.default_speed_id,area:catalog.default_area_id},size:{city:defaultCity,speed:catalog.default_speed_id},
  contribution:{case:'A'},missing:{city:defaultCity,speed:catalog.default_speed_id,area:catalog.default_area_id},
  equity:{city:defaultCity,speed:catalog.default_speed_id,area:catalog.default_area_id,case:'B'}};
 const ageGroups=new Set(catalog.groups.filter(g=>['age_0_3','age_80_plus'].includes(g.group_id)).map(g=>g.group_id));
 let showAll=false;
 const city=id=>catalog.cities.find(c=>c.city_id===id);
 const rows=id=>{if(!byCity.has(id))throw new Error('Registered city result missing');return byCity.get(id);};
 const speedLabel=id=>catalog.speeds.find(s=>s.speed_id===id)?.kmh+' km/h';
 const areaLabel=id=>catalog.minimum_areas.find(a=>a.area_id===id)?.label;
 const initial={speed:'s3p6',area:'ha1'};
 function controls(id,section,fields,prefix){
  const definitions={city:['City',catalog.cities.map(c=>[c.city_id,c.name])],speed:['Walking speed',catalog.speeds.map(s=>[s.speed_id,s.kmh+' km/h'])],area:['Minimum area',catalog.minimum_areas.map(a=>[a.area_id,a.label])],case:['Cooling requirement',Object.entries(caseNames).map(([k,v])=>[k,v])]};
  $(id).innerHTML=fields.map(field=>{const [label,choices]=definitions[field];return `<label>${label}<select aria-label="${prefix} ${label.toLowerCase()}" data-research-section="${section}" data-research-field="${field}">${choices.map(([key,text])=>`<option value="${esc(key)}" ${key===selections[section][field]?'selected':''}>${esc(text)}</option>`).join('')}</select></label>`;}).join('');
 }
 controls('cooling-controls','cooling',['speed','area'],'Cooling comparison');
 controls('size-controls','size',['city','speed'],'Park size');
 controls('contribution-controls','contribution',['case'],'Small-space contribution');
 controls('missing-controls','missing',['city','speed','area'],'Missing data');
 controls('equity-controls','equity',['city','speed','area','case'],'Equity');
 $('equity-ages').innerHTML=catalog.groups.filter(g=>g.group_id.startsWith('age_')).map(g=>`<label class="age-chip"><input type="checkbox" value="${esc(g.group_id)}" ${ageGroups.has(g.group_id)?'checked':''}>${esc(groupLabel(g.group_id))}</label>`).join('');
 function renderCooling(){
  const s=selections.cooling,p=getPolicies(),data=catalog.cities.map(c=>({city:c,...coolingComparison(rows(c.city_id),s,p)}));
  $('cooling-chart').innerHTML=data.map(d=>`<div class="chart-group"><div class="chart-group-heading"><h4>${esc(d.city.name)}</h4><span class="uncertainty-tag" data-metric="cooling-uncertainty-pp" data-city="${esc(d.city.city_id)}" data-value="${d.uncertainty_pp??''}">Vegetation uncertainty: ${pp(d.uncertainty_pp)}</span></div>${['A','B','C'].map(c=>bar(d[c],caseNames[c],{type:'cooling-coverage'})).join('')}</div>`).join('');
  const defined=data.filter(d=>d.uncertainty_pp!==null).sort((a,b)=>b.uncertainty_pp-a.uncertainty_pp);
  const losses=data.filter(d=>d.A.denominator>0).map(d=>({name:d.city.name,pp:100*d.potential_loss_count/d.A.denominator})).sort((a,b)=>b.pp-a.pp);
  $('cooling-explanation').textContent=defined.length?`At ${speedLabel(s.speed)}, with ${areaLabel(s.area).toLowerCase()}, requiring confirmed high potential reduces coverage most in ${losses[0].name} (${pp(losses[0].pp)} below conventional coverage). ${defined[0].city.name} has the widest vegetation-related interval (${pp(defined[0].uncertainty_pp)} between possible-high and confirmed-high coverage). These comparisons hold the other assumptions fixed; the differences alone do not identify their causes.`:'The selected policy leaves no population denominator. Coverage rates are undefined, not zero.';
 }
 function renderSize(){
  const s=selections.size,p=getPolicies(),data=sizeComparison(rows(s.city),s,p);
  $('size-chart').innerHTML=data.map(d=>`<div class="chart-group"><div class="chart-group-heading"><h4>${caseNames[d.case]}</h4><span class="difference-tag" data-metric="size-difference-pp" data-case="${d.case}" data-city="${esc(s.city)}" data-value="${d.pp_difference??''}">${signedPP(d.pp_difference)} · ${signed(d.count_difference)} persons</span></div>${bar(d.ha1,'At least 1 hectare',{muted:true,type:'size-coverage'})}${bar(d.none,'No minimum area',{type:'size-coverage'})}</div>`).join('');
  $('size-explanation').textContent=`In ${city(s.city).name}, removing the size rule changes conventional coverage by ${signedPP(data[0].pp_difference)} at ${speedLabel(s.speed)}. A gain in conventional access is not automatically a gain in confirmed high-potential access: compare the other two cases under the same conditions.`;
  const focus=city(context.examples.focus_city_id);
  if(focus){const reference=coolingComparison(rows(focus.city_id),initial,baseline);$('size-motivation').textContent=`In the initial reference experiment, ${focus.name} had conventional coverage of ${percent(reference.A.coverage_rate)} with the one-hectare rule at ${speedLabel(initial.speed)}. This prompted a specific question: did the size threshold hide useful smaller public spaces? We tested both area conditions at both walking speeds, keeping the other assumptions identical.`;}
  else $('size-motivation').textContent='The initial Villejuif result motivated a paired test of both area conditions, with all other assumptions held fixed. This example is not available in the current catalogue.';
  renderContributions();
 }
 function renderContributions(){
  const example=context.examples.lilas,feature=parkById.get(example.destination_id),s={city:example.city_id,speed:selections.size.speed,case:selections.contribution.case};
  if(!feature||!city(example.city_id)){$('lilas-intro').textContent='This fixed initial example is unavailable in the current catalogue.';$('locate-lilas').disabled=true;return;}
  const p=feature.properties,b=componentBounds(feature),items=smallSpaceContributions(contributions,s,getPolicies().entrances),lilas=items.find(r=>r.destination_id===example.destination_id);
  $('lilas-intro').textContent=`This is the ${city(example.city_id).name} IPR source record ${example.source_entity_id}, identified by its exact component. Other green spaces can share the name “Parc des Lilas”; their areas and contributions must not be merged.`;
  $('lilas-metrics').innerHTML=[['Accessible routing component',b.accessible_area_ha.toFixed(4)+' ha'],['High-vegetation coverage',percent(b.lower)+'–'+percent(b.upper)],['Harmonized parent polygon',b.parent_geometry_area_ha.toFixed(4)+' ha'],['Source-reported total park area',b.reported_total_area_ha===null?'Not reported':b.reported_total_area_ha.toFixed(2)+' ha']].map(([label,value])=>`<div><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join('');
  $('lilas-geometry-note').textContent=b.parent_identical?'This record has a single accessible component equal to its harmonized parent polygon. The source-reported total is rounded; use the exact component area for its vegetation coverage. Other parks can contain restricted areas or several disconnected components.':'Here, the accessible component differs from the parent polygon. Its vegetation denominator is the component area, not the whole source park.';
  const credit=lilas?.nearest_destination_credit_count??0,overlap=lilas?.overlapping_newly_served_count??0,sole=lilas?.sole_small_destination_count??0;
  $('lilas-contribution').innerHTML=`<div data-metric="lilas-credit" data-speed="${s.speed}" data-case="${s.case}" data-value="${credit}"><strong>${number(credit)}</strong><span>newly covered modeled fiscal persons receive a nearest-destination credit here</span></div><p>At ${speedLabel(s.speed)}, for <b>${esc(caseNames[s.case].toLowerCase())}</b>, removing the one-hectare rule. ${number(overlap)} newly served persons can reach this component; ${number(sole)} have it as their sole reachable smaller destination in this model.</p>`;
  $('locate-lilas').disabled=false;
  const others=items.filter(r=>r.destination_id!==example.destination_id),visible=showAll?others:others.slice(0,6),max=Math.max(1,...others.map(r=>r.overlapping_newly_served_count));
  $('other-small-spaces').innerHTML=visible.length?visible.map(r=>{const f=parkById.get(r.destination_id);if(!f)return '';const q=f.properties;
   return `<div class="small-space-story" data-component="${esc(r.destination_id)}"><div><h5>${esc(featureName(f))}</h5><p>${(q.accessible_area_m2/10000).toFixed(4)} ha · high vegetation ${percent(q.high_coverage_lower)}–${percent(q.high_coverage_upper)} · ${q.case_B?'confirmed high':q.case_C?'possible high only':'not possible high under the retained bound'}</p></div><button class="quiet" data-locate-research="${esc(r.destination_id)}">Locate on maps</button><div class="small-space-bars"><div><span>Nearest credit</span><i style="width:${100*r.nearest_destination_credit_count/max}%;background:${palette[s.case]}"></i><strong data-metric="small-space-credit" data-value="${r.nearest_destination_credit_count}">${number(r.nearest_destination_credit_count)} persons</strong></div><div><span>Overlapping reach</span><i style="width:${100*r.overlapping_newly_served_count/max}%;background:${palette[s.case]};opacity:.35"></i><strong>${number(r.overlapping_newly_served_count)} persons</strong></div></div></div>`;
  }).join(''):'<p>No other smaller spaces contribute under these speed, cooling-case and entrance conditions.</p>';
  $('more-small-spaces').hidden=others.length<=6;$('more-small-spaces').textContent=showAll?'Show fewer spaces':'Show all contributing smaller spaces';$('more-small-spaces').setAttribute('aria-expanded',String(showAll));
 }
 function renderMissing(){
  const s=selections.missing,p=getPolicies();
  $('classification-chart').innerHTML=catalog.minimum_areas.map(area=>{const summary=classificationSummary(parks,area.minimum_m2);
   return `<div class="classification-group ${s.area===area.area_id?'active':''}" data-area="${area.area_id}"><div class="chart-group-heading"><h4>${esc(area.label)} · ${number(summary.total)} components</h4>${s.area===area.area_id?'<span class="panel-badge">Selected area condition</span>':''}</div>${stack([{key:'robust',label:'Robust category',count:summary.robust,color:palette.B},{key:'uncertain',label:'Category uncertain',count:summary.uncertain}],summary.total)}<p class="case-note">Robust categories: ${number(summary.robust_categories.Low)} Low · ${number(summary.robust_categories.Moderate)} Moderate · ${number(summary.robust_categories.High)} High.</p></div>`;
  }).join('');
  const data=populationBreakdown(rows(s.city),s,p),labels={confirmed:'Confirmed high-cooling accessibility',uncertain:'Access dependent on vegetation-data uncertainty',conventional:'Conventional access without possible high-cooling access',none:'No demonstrated conventional access'};
  $('population-breakdown-caption').textContent=`${city(s.city).name} · ${speedLabel(s.speed)} · ${areaLabel(s.area)}. Four mutually exclusive groups partition ${number(data.denominator)} modeled fiscal persons: B, C−B, A−C and total−A.`;
  $('population-breakdown').innerHTML=stack(data.parts.map(part=>({...part,label:labels[part.key]})),data.denominator,{unit:'persons',id:'population-partition-bar'});
  const uncertain=data.parts.find(part=>part.key==='uncertain');
  $('missing-explanation').textContent=uncertain.count>1e-6?`For ${city(s.city).name}, ${number(uncertain.count)} modeled persons (${percent(uncertain.rate)}) have possible high-potential access without confirmed high-potential access. The model cannot resolve that difference from the current vegetation evidence.`:`In ${city(s.city).name}, no modeled population changes category between confirmed-high and possible-high access under these conditions. That agreement at the grid origins does not resolve the missing vegetation evidence in individual parks.`;
  const paris=city(context.examples.uncertainty_city_id);
  if(paris){const ref=coolingComparison(rows(paris.city_id),initial,baseline);$('paris-motivation').textContent=`In the initial ${speedLabel(initial.speed)}, one-hectare reference experiment, ${paris.name} high-potential coverage ranged from ${percent(ref.B.coverage_rate)} to ${percent(ref.C.coverage_rate)}. That ${pp(ref.uncertainty_pp)} interval affects ${number(ref.uncertainty_count)} modeled persons. Its size makes the vegetation evidence a question to investigate, rather than a reason to choose one missing-data assumption as fact.`;}
  else $('paris-motivation').textContent='The initial Paris proof of concept showed a large vegetation-related coverage interval. Its original city records are not loaded in this catalogue.';
 }
 function renderEquity(){
  const s=selections.equity,p=getPolicies(),population=['population',...ageGroups],households=['households','poor_households'];
  const renderGroup=(ids,id)=>{$(id).innerHTML=equityComparison(rows(s.city),s,p,ids).map(({row,reference,pp_difference})=>bar(row,groupLabel(row.group_id),{type:'equity-coverage',detail:row.group_id===row.equity_reference_group?'Reference group':`${signedPP(pp_difference)} vs ${groupLabel(reference.group_id).toLowerCase()}`})).join('');};
  renderGroup(population,'equity-population-chart');renderGroup(households,'equity-household-chart');
  const examples=context.examples.contrast_city_ids.filter(id=>city(id));
  if(examples.length){$('equity-contrast').textContent=`Initial reference conditions: ${speedLabel(initial.speed)}, at least one hectare, confirmed high potential, baseline allocation and imputation. `+examples.map(id=>{const data=equityComparison(rows(id),{...initial,case:'B'},baseline,['poor_households','age_80_plus']);return `${city(id).name}: poor-household coverage is ${percent(data[0].row.coverage_rate)}, ${signedPP(data[0].pp_difference)} relative to all households; age 80+ coverage is ${percent(data[1].row.coverage_rate)}, ${signedPP(data[1].pp_difference)} relative to total population.`;}).join(' ');}
  else $('equity-contrast').textContent='The initial Cachan and Villejuif examples are not loaded in this catalogue.';
 }
 function renderGeometry(){
  const a=context.initial_geometry_audit;
  $('geometry-audit').innerHTML=[['Eligible components in the initial audit',a.eligible_components],['Geometries different from parent parks',a.different_parent_geometry],['Confirmed-high memberships changed',a.confirmed_membership_changes],['Possible-high memberships changed',a.possible_membership_changes]].map(([label,value])=>`<div><span>${esc(label)}</span><strong>${number(value)}</strong></div>`).join('');
  $('geometry-audit-note').innerHTML=`${esc(a.scope)}. The last two values compare correct accessible-component membership with the incorrect use of whole-parent vegetation fractions. These are geometry-audit results, not measured cooling effects. <a href="./data/research_context.json" target="_blank" rel="noopener">Audit source and checksum</a>.`;
 }
 const renderers={cooling:renderCooling,size:renderSize,contribution:renderContributions,missing:renderMissing,equity:renderEquity};
 function safe(action){try{$('research-error').hidden=true;action();}catch(e){$('research-error').hidden=false;$('research-error').textContent='Research comparison unavailable: '+e.message+'. Results have not been replaced by zeros.';}}
 function refresh(){safe(()=>{const p=getPolicies();$('research-policy-note').textContent=`Research charts use the shared sensitivity settings: ${policyNames[p.entrances]}; ${policyNames[p.allocation]}; ${policyNames[p.imputation]}. City, speed and area controls below are independent of the two map panels. The fixed small-space contribution example retains its explicitly labelled baseline weights.`;renderCooling();renderSize();renderMissing();renderEquity();renderGeometry();});}
 $('research-findings').addEventListener('change',e=>{
  const {researchSection:section,researchField:field}=e.target.dataset;
  if(section&&field){selections[section][field]=e.target.value;safe(renderers[section]);}
  if(e.target.closest('#equity-ages')){ageGroups.clear();$('equity-ages').querySelectorAll('input:checked').forEach(n=>ageGroups.add(n.value));safe(renderEquity);}
 });
 async function locate(id){
  const button=id===context.examples.lilas.destination_id?$('locate-lilas'):$('other-small-spaces').querySelector(`[data-locate-research="${CSS.escape(id)}"]`);
  if(button)button.disabled=true;
  try{await onLocate({destinationId:id,cityId:context.examples.lilas.city_id,speedId:selections.size.speed,caseId:selections.contribution.case});}
  catch(e){safe(()=>{throw e;});}
  finally{if(button)button.disabled=false;}
 }
 $('locate-lilas').addEventListener('click',()=>locate(context.examples.lilas.destination_id));
 $('other-small-spaces').addEventListener('click',e=>{const b=e.target.closest('[data-locate-research]');if(b)locate(b.dataset.locateResearch);});
 $('more-small-spaces').addEventListener('click',()=>{showAll=!showAll;safe(renderContributions);});
 refresh();return {refresh,selections};
}
