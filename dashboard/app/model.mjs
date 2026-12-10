// Catalogue-driven joins and display transformations; no GIS routing or raster work.
export function decode(table) {
  if (!Array.isArray(table.columns) || !Array.isArray(table.rows)) throw new Error('Invalid columnar asset');
  return table.rows.map(row => {
    if(row.length!==table.columns.length) throw new Error('Invalid columnar row width');
    return Object.fromEntries(table.columns.map((key,i)=>[key,row[i]]));
  });
}
export function experimentId(selection) {return `${selection.area}_${selection.speed}_${selection.case}`;}
export function selectAggregate(rows,selection,policies,group) {
  return rows.find(r=>r.area_id===selection.area && r.speed_id===selection.speed && r.case===selection.case && r.group_id===group && r.entrance_scenario===policies.entrances && r.allocation===policies.allocation && r.imputation===policies.imputation);
}
export function selectScenarios(rows,selection,policies) {
  const id=experimentId(selection);
  return new Map(rows.filter(r=>r.experiment_id===id && r.entrance_scenario===policies.entrances).map(r=>[r.grid_index,r]));
}
export function included(properties,policy) {
  return policy==='include_all' || (properties.imputed_200m===false && (policy!=='exclude_either_imputed' || properties.imputed_1km===false));
}
export function allocatedCount(properties,group,policies) {
  return included(properties,policies.imputation) ? (properties[`${policies.allocation}_${group.field}`]??0) : 0;
}
export function comparison(left,right) {
  if(!left || !right)return null;
  if(left===right)return {count:0,pp:left.coverage_rate===null?null:0,semanticCountLower:0,semanticCountUpper:0};
  return {count:right.covered_count-left.covered_count, pp:left.coverage_rate===null || right.coverage_rate===null ? null :100*(right.coverage_rate-left.coverage_rate),
    // Conservative compatible-interval subtraction, not a jointly sharp bound.
    semanticCountLower:right.semantic_covered_count_lower-left.semantic_covered_count_upper,
    semanticCountUpper:right.semantic_covered_count_upper-left.semantic_covered_count_lower};
}
export function changeState(left,right) {
  if(!left || !right)return 'unavailable';
  return left.served ? (right.served?'both':'left') : (right.served?'right':'neither');
}
export function targetEligible(properties,selection,catalog) {
  const area=catalog.minimum_areas.find(a=>a.area_id===selection.area);
  return !!area && properties.accessible_area_m2>=area.minimum_m2 && properties[`case_${selection.case}`]===true;
}
export function groupLabel(id) {
  if(id.startsWith('age_'))return 'Age '+id.slice(4).replace('_plus','+').replace('_','–');
  return id.replaceAll('_',' ').replace(/^./,s=>s.toUpperCase());
}
export function project([lon,lat]) {
  const r=Math.PI/180;
  return [lon*6378137*r,-6378137*Math.log(Math.tan(Math.PI/4+lat*r/2))];
}
export function geometryPath(geometry) {
  const polygons=geometry.type==='Polygon'?[geometry.coordinates]:geometry.type==='MultiPolygon'?geometry.coordinates:[];
  return polygons.map(poly=>poly.map(ring=>ring.map((coord,i)=>`${i?'L':'M'}${project(coord).map(n=>n.toFixed(2)).join(',')}`).join('')+'Z').join('')).join('');
}
export function cityView(bounds) {
  const [x0,y1]=project(bounds.slice(0,2)),[x1,y0]=project(bounds.slice(2));
  const side=Math.max(x1-x0,y1-y0)*1.12;
  return [(x0+x1-side)/2,(y0+y1-side)/2,side,side];
}
export const percent=v=>v===null||v===undefined||!Number.isFinite(v)?'—':new Intl.NumberFormat('en-GB',{style:'percent',maximumFractionDigits:2}).format(v);
export const number=v=>v===null||v===undefined||!Number.isFinite(v)?'—':new Intl.NumberFormat('en-GB',{maximumFractionDigits:1}).format(v);
export const signed=v=>v===null||v===undefined?'—':(v>0?'+':'')+number(v);

export function featureName(feature){const value=feature.properties.names_json;if(Array.isArray(value))return value.join(' / ');try{const decoded=JSON.parse(value);return Array.isArray(decoded)?decoded.join(' / '):String(decoded);}catch{return String(value||'Unnamed public space');}}
