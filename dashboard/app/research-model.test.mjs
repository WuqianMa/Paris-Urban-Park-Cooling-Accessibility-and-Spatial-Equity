import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {decode,included} from './model.mjs';
import {coolingComparison,populationBreakdown,sizeComparison,classificationSummary,equityComparison,smallSpaceContributions,componentBounds,formatPercentagePoints} from './research-model.mjs';
const base=new URL('../data/park_size/',import.meta.url),read=async p=>JSON.parse(await readFile(new URL(p,base)));
const cat=await read('catalog.json'),parks=(await read('accessible_components.geojson')).features,grids=(await read('population_grids.geojson')).features;
const data=new Map(await Promise.all(cat.cities.map(async c=>[c.city_id,{rows:decode(await read(c.aggregate_asset)),size:decode(await read(c.size_difference_asset)),scenarios:decode(await read(c.scenario_asset))}])));
const contributions=decode(await read('focus_contributions.json'));
const policies=[];for(const entrances of cat.controls.entrances)for(const allocation of cat.controls.allocation)for(const imputation of cat.controls.imputation)policies.push({entrances,allocation,imputation});
const close=(a,b)=>{if(a===null||b===null)assert.equal(a,b);else assert.ok(Math.abs(a-b)<1e-5,`${a} differs from ${b}`);};
function* conditions(){for(const city of cat.cities)for(const speed of cat.speeds)for(const area of cat.minimum_areas)for(const policy of policies)yield {city,selection:{speed:speed.speed_id,area:area.area_id},policy};}

test('all cooling bars and pp intervals match existing aggregate and semantic outputs',()=>{
 let checked=0;for(const {city,selection,policy} of conditions()){
  const d=coolingComparison(data.get(city.city_id).rows,selection,policy);
  close(d.uncertainty_count,d.C.semantic_covered_count_upper-d.B.semantic_covered_count_lower);
  close(d.uncertainty_pp,d.B.semantic_coverage_rate_upper===null?null:100*(d.B.semantic_coverage_rate_upper-d.B.semantic_coverage_rate_lower));
  for(const key of ['A','B','C']){assert.equal(d[key].city_id,city.city_id);close(d[key].coverage_rate,d[key].denominator>0?d[key].covered_count/d[key].denominator:null);checked++;}
 }assert.equal(checked,cat.cities.length*cat.speeds.length*cat.minimum_areas.length*policies.length*3);
});
test('four population parts match independently weighted validated grid statuses under every policy',()=>{
 for(const {city,selection,policy} of conditions()){
  const d=data.get(city.city_id),partition=populationBreakdown(d.rows,selection,policy);
  const lookups=Object.fromEntries(['A','B','C'].map(c=>[c,new Map(d.scenarios.filter(r=>r.experiment_id===`${selection.area}_${selection.speed}_${c}`&&r.entrance_scenario===policy.entrances).map(r=>[r.grid_index,r.served]))]));
  const expected={confirmed:0,uncertain:0,conventional:0,none:0};let total=0;
  for(const f of grids.filter(f=>f.properties.city_id===city.city_id)){
   const p=f.properties,w=included(p,policy.imputation)?p[policy.allocation+'_population']:0;
   const a=lookups.A.get(p.grid_index),b=lookups.B.get(p.grid_index),c=lookups.C.get(p.grid_index);
   assert.equal(typeof a,'boolean');assert.equal(typeof b,'boolean');assert.equal(typeof c,'boolean');
   expected[b?'confirmed':c?'uncertain':a?'conventional':'none']+=w;total+=w;
  }
  close(partition.denominator,total);close(partition.parts.reduce((n,p)=>n+p.count,0),total);
  for(const part of partition.parts){close(part.count,expected[part.key]);close(part.rate,total>0?part.count/total:null);}
 }
});
test('size chart differences match precomputed size-difference tables for all cities and policies',()=>{
 for(const city of cat.cities)for(const speed of cat.speeds)for(const policy of policies){
  const d=data.get(city.city_id);
  for(const r of sizeComparison(d.rows,{speed:speed.speed_id},policy)){
   const expected=d.size.find(v=>v.speed_id===speed.speed_id&&v.case===r.case&&v.group_id==='population'&&v.entrance_scenario===policy.entrances&&v.allocation===policy.allocation&&v.imputation===policy.imputation);
   assert.ok(expected);close(r.pp_difference,expected.coverage_pp_difference);close(r.count_difference,expected.additional_covered_count);
  }
 }
});
test('equity bars preserve own-group denominators and precomputed matched-unit pp gaps',()=>{
 for(const {city,selection,policy} of conditions())for(const c of ['A','B','C']){
  for(const {row,reference,pp_difference} of equityComparison(data.get(city.city_id).rows,{...selection,case:c},policy,cat.groups.map(g=>g.group_id))){
   close(pp_difference,row.equity_gap_pp);assert.equal(row.unit,reference.unit);
   close(row.coverage_rate,row.denominator>0?row.covered_count/row.denominator:null);
   if(row.group_id==='poor_households'){assert.equal(row.unit,'households');assert.equal(reference.group_id,'households');}
  }
 }
});
test('component classification stacks partition unique exact routing components, including robust Low/Moderate',()=>{
 for(const area of cat.minimum_areas){const r=classificationSummary(parks,area.minimum_m2),raw=parks.filter(f=>f.properties.case_A&&f.properties.accessible_area_m2>=area.minimum_m2);
  assert.equal(r.total,raw.length);assert.equal(r.robust+r.uncertain,r.total);assert.equal(Object.values(r.robust_categories).reduce((n,v)=>n+v,0),r.robust);
  assert.equal(r.uncertain,raw.filter(f=>f.properties.classification_uncertain).length);
 }
});
test('Lilas geometry and every contribution speed/case/evidence are read from source fields',()=>{
 const feature=parks.find(f=>f.properties.parent_source_entity_id==='4218'),p=feature.properties,b=componentBounds(feature);
 close(b.accessible_area_ha,p.accessible_area_m2/10000);close(b.parent_geometry_area_ha,p.parent_geometry_area_m2/10000);assert.equal(b.parent_identical,true);
 assert.notEqual(b.reported_total_area_ha,b.accessible_area_ha);close(b.lower,p.high_coverage_lower);close(b.upper,p.high_coverage_upper);
 for(const speed of cat.speeds)for(const c of ['A','B','C'])for(const entrances of cat.controls.entrances){
  const r=smallSpaceContributions(contributions,{city:cat.focus_city_id,speed:speed.speed_id,case:c},entrances);
  const raw=contributions.filter(v=>v.city_id===cat.focus_city_id&&v.speed_id===speed.speed_id&&v.case===c&&v.entrance_scenario===entrances&&v.group_id==='population'&&v.allocation==='area_uniform'&&v.imputation==='include_all');
  assert.equal(r.length,raw.length);close(r.reduce((n,v)=>n+v.nearest_destination_credit_count,0),raw.reduce((n,v)=>n+v.nearest_destination_credit_count,0));
 }
});
test('fixed initial geometry audit is derived from the accepted asset, not chart constants',async()=>{
 const context=JSON.parse(await readFile(new URL('./dist/data/research_context.json',import.meta.url)));
 const source=await readFile(new URL('../data/reference/initial_components.geojson',import.meta.url));
 const r=JSON.parse(source).features.map(f=>f.properties),a=context.initial_geometry_audit;
 assert.equal(a.source_sha256,createHash('sha256').update(source).digest('hex'));
 assert.equal(a.eligible_components,r.length);assert.equal(a.different_parent_geometry,r.filter(p=>!p.parent_geometry_identical).length);
 assert.equal(a.confirmed_membership_changes,r.filter(p=>p.case_B!==(p.parent_high_lower_for_audit_only>.5)).length);
 assert.equal(a.possible_membership_changes,r.filter(p=>p.case_C!==(p.parent_high_upper_for_audit_only>.5)).length);
 assert.deepEqual([a.eligible_components,a.different_parent_geometry,a.confirmed_membership_changes,a.possible_membership_changes],[187,71,15,9]);
});
test('new city results require no special city code and zero denominators remain undefined',()=>{
 const policy={entrances:'tagged_only',allocation:'area_uniform',imputation:'include_all'},s={speed:'custom_speed',area:'none'};
 const rows=['A','B','C'].map(c=>({city_id:'ADDED_CITY',case:c,area_id:'none',speed_id:'custom_speed',group_id:'population',entrance_scenario:policy.entrances,allocation:policy.allocation,imputation:policy.imputation,denominator:0,covered_count:0,coverage_rate:null}));
 const d=populationBreakdown(rows,s,policy);assert.equal(d.denominator,0);assert.ok(d.parts.every(p=>p.rate===null));
 rows[0].denominator=1;assert.throws(()=>coolingComparison(rows,s,policy),/denominators/);
});

test('small nonzero percentage-point intervals remain visibly nonzero',()=>{
 assert.equal(formatPercentagePoints(.0035),'0.0035 pp');
 assert.equal(formatPercentagePoints(-.0035),'-0.0035 pp');
 assert.equal(formatPercentagePoints(.0035,{signed:true}),'+0.0035 pp');
 assert.equal(formatPercentagePoints(0),'0.00 pp');
 assert.equal(formatPercentagePoints(null),'—');
});
