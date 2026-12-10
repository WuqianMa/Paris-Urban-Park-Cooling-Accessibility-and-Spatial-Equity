// Arithmetic on the validated catalogue outputs. No GIS, routing or imputation.
import {selectAggregate} from './model.mjs';
const CASES=['A','B','C'];
function required(rows,selection,policies,group){
  const row=selectAggregate(rows,selection,policies,group);
  if(!row)throw new Error(`Missing validated result: ${selection.area}/${selection.speed}/${selection.case}/${group}`);
  return row;
}
export function coolingComparison(rows,selection,policies,group='population'){
  const result=Object.fromEntries(CASES.map(c=>[c,required(rows,{...selection,case:c},policies,group)]));
  const {A,B,C}=result,eps=1e-6;
  if(Math.abs(A.denominator-B.denominator)>eps||Math.abs(A.denominator-C.denominator)>eps)throw new Error('Unmatched group denominators');
  if(B.covered_count>C.covered_count+eps||C.covered_count>A.covered_count+eps)throw new Error('Non-nested coverage');
  return {...result,uncertainty_count:C.covered_count-B.covered_count,uncertainty_pp:A.denominator>0?100*(C.covered_count-B.covered_count)/A.denominator:null,
    definite_loss_count:A.covered_count-C.covered_count,potential_loss_count:A.covered_count-B.covered_count};
}
export function populationBreakdown(rows,selection,policies){
  const {A,B,C}=coolingComparison(rows,selection,policies),D=A.denominator;
  const parts=[{key:'confirmed',count:B.covered_count},{key:'uncertain',count:C.covered_count-B.covered_count},
    {key:'conventional',count:A.covered_count-C.covered_count},{key:'none',count:D-A.covered_count}];
  if(parts.some(p=>p.count< -1e-6))throw new Error('Negative population partition');
  return {denominator:D,parts:parts.map(p=>({...p,count:Math.max(0,p.count),rate:D>0?p.count/D:null}))};
}
export function sizeComparison(rows,selection,policies){
  return CASES.map(c=>{
    const ha1=required(rows,{...selection,area:'ha1',case:c},policies,'population'),none=required(rows,{...selection,area:'none',case:c},policies,'population');
    if(Math.abs(ha1.denominator-none.denominator)>1e-6)throw new Error('Size experiments have different denominators');
    return {case:c,ha1,none,count_difference:none.covered_count-ha1.covered_count,pp_difference:none.coverage_rate===null||ha1.coverage_rate===null?null:100*(none.coverage_rate-ha1.coverage_rate)};
  });
}
export function classificationSummary(features,minimumArea){
  const unique=new Map(features.map(f=>[f.properties.destination_id,f.properties]));
  const rows=[...unique.values()].filter(p=>p.case_A&&p.accessible_area_m2>=minimumArea);
  const robust=rows.filter(p=>p.classification_uncertain===false),uncertain=rows.filter(p=>p.classification_uncertain===true);
  if(robust.length+uncertain.length!==rows.length)throw new Error('Missing component classification flag');
  return {total:rows.length,robust:robust.length,uncertain:uncertain.length,robust_categories:Object.fromEntries(['Low','Moderate','High'].map(c=>[c,robust.filter(p=>p.definitive_category===c).length]))};
}
export function equityComparison(rows,selection,policies,groups){
  return groups.map(id=>{
    const row=required(rows,selection,policies,id),reference=required(rows,selection,policies,row.equity_reference_group);
    if(reference.unit!==row.unit)throw new Error('Population and household denominators mixed');
    return {row,reference,pp_difference:row.coverage_rate===null||reference.coverage_rate===null?null:100*(row.coverage_rate-reference.coverage_rate)};
  });
}
export function smallSpaceContributions(rows,{city,speed,case:caseId},entrances){
  return rows.filter(r=>r.city_id===city&&r.speed_id===speed&&r.case===caseId&&r.group_id==='population'&&r.entrance_scenario===entrances&&r.allocation==='area_uniform'&&r.imputation==='include_all')
    .sort((a,b)=>b.nearest_destination_credit_count-a.nearest_destination_credit_count||a.destination_id.localeCompare(b.destination_id));
}
export function componentBounds(feature){
  const p=feature.properties;
  return {accessible_area_ha:p.accessible_area_m2/10000,parent_geometry_area_ha:p.parent_geometry_area_m2/10000,
    reported_total_area_ha:p.parent_reported_total_area_ha_single_value,lower:p.high_coverage_lower,upper:p.high_coverage_upper,parent_identical:p.parent_geometry_identical};
}

// Keep a small nonzero interval visible instead of rounding it to "0.00 pp".
export function formatPercentagePoints(value,{signed=false}={}){
  if(value===null||!Number.isFinite(value))return '—';
  const digits=Math.abs(value)>0&&Math.abs(value)<.01?value.toPrecision(2):value.toFixed(2);
  return (signed&&value>0?'+':'')+digits+' pp';
}
