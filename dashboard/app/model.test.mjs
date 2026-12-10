import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {decode,experimentId,selectAggregate,selectScenarios,included,allocatedCount,comparison,changeState,targetEligible,geometryPath,groupLabel,featureName} from './model.mjs';
test('columnar decoding refuses silent truncation',()=>{assert.deepEqual(decode({columns:['a'],rows:[[3]]}),[{a:3}]);assert.throws(()=>decode({columns:['a'],rows:[[1,2]]}));});
test('unregistered-in-frontend city and opaque grid ids need no UI changes',()=>{
 const selection={area:'none',speed:'s3p6',case:'C'},policies={entrances:'tagged_only',allocation:'centroid_assignment',imputation:'exclude_either_imputed'};
 const row={city_id:'NEW_CITY',area_id:'none',speed_id:'s3p6',case:'C',group_id:'poor_households',entrance_scenario:policies.entrances,allocation:policies.allocation,imputation:policies.imputation,denominator:20,covered_count:10,coverage_rate:.5};
 assert.equal(selectAggregate([row],selection,policies,'poor_households'),row);
 assert.equal(selectScenarios([{grid_index:10039,experiment_id:experimentId(selection),entrance_scenario:'tagged_only',served:true}],selection,policies).get(10039).served,true);
});
test('imputation unknown never becomes observed; allocated poor households stay households',()=>{
 const p={imputed_200m:false,imputed_1km:null,area_uniform_poor_households:12,area_uniform_population:230};
 assert.equal(included(p,'exclude_either_imputed'),false);assert.equal(included(p,'exclude_200m_imputed'),true);
 assert.equal(allocatedCount(p,{field:'poor_households'},{allocation:'area_uniform',imputation:'include_all'}),12);
});
test('undefined rate and self-comparison stay distinct from zero percent',()=>{
 const a={covered_count:0,coverage_rate:null,semantic_covered_count_lower:0,semantic_covered_count_upper:0};assert.equal(comparison(a,a).pp,null);
 const b={covered_count:20,coverage_rate:.2,semantic_covered_count_lower:10,semantic_covered_count_upper:40};assert.deepEqual(comparison(b,b),{count:0,pp:0,semanticCountLower:0,semanticCountUpper:0});
});
test('exact component area and selected case control map targets',()=>{
 const cat={minimum_areas:[{area_id:'ha1',minimum_m2:10000},{area_id:'none',minimum_m2:0}]};
 assert.equal(targetEligible({accessible_area_m2:9999.99,case_B:true},{area:'ha1',case:'B'},cat),false);
 assert.equal(targetEligible({accessible_area_m2:10000,case_B:true},{area:'ha1',case:'B'},cat),true);
 assert.equal(targetEligible({accessible_area_m2:20,case_B:false,case_C:true},{area:'none',case:'B'},cat),false);
 assert.equal(changeState({served:false},{served:true}),'right');
});
test('multipart polygons and holes retain all rings for even-odd rendering',()=>{
 const ring=[[2,48],[2.1,48],[2.1,48.1],[2,48]];
 const path=geometryPath({type:'MultiPolygon',coordinates:[[ring,ring],[ring]]});assert.equal((path.match(/M/g)||[]).length,3);assert.equal((path.match(/Z/g)||[]).length,3);
 assert.equal(groupLabel('age_80_plus'),'Age 80+');assert.equal(groupLabel('age_0_3'),'Age 0–3');
});
test('real bundle: all cities have 12 experiments and correct poor-household joins',async()=>{
 const base=new URL('../data/park_size/',import.meta.url),cat=JSON.parse(await readFile(new URL('catalog.json',base)));
 assert.equal(cat.experiments.filter(e=>e.core_matrix).length,12);
 for(const c of cat.cities){
  const rows=decode(JSON.parse(await readFile(new URL(c.aggregate_asset,base))));
  const p={entrances:cat.baseline.entrance,allocation:cat.baseline.allocation,imputation:cat.baseline.imputation};
  for(const e of cat.experiments.filter(e=>e.core_matrix)){
   const s={area:e.area_id,speed:e.speed_id,case:e.case},r=selectAggregate(rows,s,p,'poor_households');assert.ok(r);assert.equal(r.unit,'households');assert.ok(r.denominator>=r.covered_count);assert.ok(r.semantic_covered_count_lower<=r.covered_count+1e-6&&r.semantic_covered_count_upper>=r.covered_count-1e-6);
  }
 }
});

test('GeoJSON driver may decode names JSON into an array; both encodings remain searchable',()=>{
 assert.equal(featureName({properties:{names_json:['Parc des Lilas','Garden']}}),'Parc des Lilas / Garden');
 assert.equal(featureName({properties:{names_json:'["Parc des Lilas"]'}}).toLocaleLowerCase(),'parc des lilas');
 assert.equal(featureName({properties:{}}),'Unnamed public space');
});
