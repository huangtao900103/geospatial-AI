"""Registered deterministic operators for the local scene workbench."""
import copy
import math
from collections import defaultdict
from backend.core.geo_services import GeoError

ATOMS=[
 ('A01','授权数据查询','选取已登记的数据版本','输入','空间、表格或栅格'),
 ('A02','对象属性关联','按对象编号连接业务台账','空间＋表格','空间'),
 ('A03','数据预处理','检查几何并保留原始来源','空间','空间'),
 ('A04','空间筛选与裁剪','按明确范围裁剪矢量对象或原生栅格','空间或栅格','空间或栅格'),
 ('A05','距离缓冲','按米生成距离范围','空间','空间'),
 ('A06','空间合并去重','合并重叠范围，避免重复统计','空间','空间'),
 ('A07','空间叠加','获取两组空间对象的相交部分','空间＋空间','空间'),
 ('A08','分区统计','分组汇总对象或栅格指标','空间、表格或栅格','统计'),
 ('A09','时期指标对比','按同一口径计算差值与变化率','统计＋统计','统计'),
 ('A10','规则判断','按指标阈值分类并记录原因','空间或表格','原类型＋规则'),
 ('A11','候选方案比较','同预算比较覆盖增量与投入效率','空间＋候选点','方案'),
 ('A12','成果整理','保存图层、明细、指标和来源','任意结果','成果'),
 ('A13','光谱指数生产','按明确波段映射生产NDVI、NDWI或NDBI原生栅格','多波段栅格','指数栅格＋统计')]


def number(value,label,minimum=None,maximum=None):
    try:
        if isinstance(value,bool) or value is None or value=='':raise ValueError()
        n=float(value)
        if not math.isfinite(n) or minimum is not None and n<minimum or maximum is not None and n>maximum:raise ValueError()
        return n
    except (ValueError,TypeError):raise GeoError('INVALID_PARAMETER',label+'无效，请核对数值和范围',422)


def bundle(asset):
    if asset.get('geojson'):rows=[{'id':str(f.get('id',i)),**f.get('properties',{})} for i,f in enumerate(asset['geojson']['features'])]
    elif asset.get('document'):rows=[dict(zip(asset['document']['headers'],r['values'])) for r in asset['document']['rows']]
    else:rows=[]
    return {'geojson':copy.deepcopy(asset.get('geojson')),'rows':rows,'metrics':{'record_count':len(rows)},'asset_id':asset['id'],'filename':asset.get('filename'),'raster':asset.get('raster'),'_file':asset.get('_file'),'lineage':[{'id':asset['id'],'version':asset.get('version',1),'sha256':asset.get('sha256')}],'warnings':[]}


def spatial(value):
    if not value.get('geojson'):raise GeoError('SPATIAL_INPUT_REQUIRED','此步骤需要空间数据，表格或附件不能代替',422)
    return value['geojson']['features']


def projection(features):
    from shapely.geometry import shape
    bounds=[shape(f['geometry']).bounds for f in features]
    if not bounds:raise GeoError('EMPTY_SPATIAL_INPUT','没有空间对象可参与计算',422)
    west=min(b[0] for b in bounds);east=max(b[2] for b in bounds);south=min(b[1] for b in bounds);north=max(b[3] for b in bounds)
    if east-west>6 or north-south>6:raise GeoError('REGION_LIMIT','距离和面积运算须先限定到跨度6度内的区域',422)
    lon=(west+east)/2;lat=(south+north)/2
    return f'EPSG:{(32600 if lat>=0 else 32700)+min(60,max(1,int((lon+180)//6)+1))}'


def reproject(geom,source,target):
    from rasterio.warp import transform_geom
    from shapely.geometry import shape, mapping
    return shape(transform_geom(source,target,mapping(geom) if hasattr(geom,'geom_type') else geom))


def finish(features,source,metrics=None):
    rows=[{'id':str(f['id']),**f.get('properties',{})} for f in features]
    return {**copy.deepcopy(source),'geojson':{'type':'FeatureCollection','features':features},'rows':rows,'metrics':metrics or {'record_count':len(rows)}}


def execute(atom,inputs,params,get_asset):
    from shapely.geometry import shape,mapping,box
    from shapely.ops import unary_union
    p=params or {};src=copy.deepcopy(inputs[0]) if inputs else {}
    if atom=='A01':return bundle(get_asset(p.get('asset_id')))
    if not src:raise GeoError('INPUT_REQUIRED','步骤缺少上游输入',422)
    if atom=='A03':
        for f in spatial(src):
            if not shape(f['geometry']).is_valid:raise GeoError('INVALID_GEOMETRY','几何无效，需修正源数据后再运行',422)
        src['metrics']['valid_geometry_count']=len(spatial(src));return src
    if atom=='A02':
        other=inputs[1] if len(inputs)>1 else bundle(get_asset(p.get('table_asset_id')))
        key=p.get('key','id');other_key=p.get('other_key',key);index={}
        for row in other['rows']:
            value=str(row.get(other_key,''))
            if not value or value in index:raise GeoError('JOIN_KEY','关联表主键为空或重复，请先修正',422)
            index[value]=row
        count=0
        for f in spatial(src):
            value=str(f.get('id') if key=='id' else f.get('properties',{}).get(key,''));row=index.get(value)
            f['properties']['_matched']=bool(row)
            if row:
                count+=1
                for k,v in row.items():f['properties']['joined_'+k]=v
        src=finish(spatial(src),src,{'record_count':len(spatial(src)),'matched':count,'unmatched':len(spatial(src))-count})
        src['lineage']+=other['lineage'];return src
    if atom=='A04':
        b=p.get('bbox')
        if not isinstance(b,list) or len(b)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in b) or b[0]>=b[2] or b[1]>=b[3]:raise GeoError('RANGE_REQUIRED','请明确西、南、东、北四个边界数值',422)
        if src.get('raster'):
            from backend.workflows.platform_raster import clip_raster
            return clip_raster(src,b)
        boundary=box(*b);features=[]
        for f in spatial(src):
            g=shape(f['geometry']).intersection(boundary)
            if not g.is_empty:features.append({**f,'geometry':mapping(g)})
        return finish(features,src)
    if atom=='A05':
        distance=number(p.get('distance_m'),'缓冲距离（米）',.01,100000);features=spatial(src);crs=projection(features)
        return finish([{**f,'geometry':mapping(reproject(reproject(f['geometry'],'EPSG:4326',crs).buffer(distance),crs,'EPSG:4326'))} for f in features],src,{'record_count':len(features),'distance_m':distance,'projection':crs})
    if atom=='A06':
        fs=[f for v in inputs for f in spatial(v)]
        if len(fs)>10000:raise GeoError('CAPACITY','合并对象超过10000个，请先筛选',422)
        g=unary_union([shape(f['geometry']) for f in fs])
        out=finish([] if g.is_empty else [{'type':'Feature','id':'union','properties':{'source_count':len(fs)},'geometry':mapping(g)}],src)
        out['lineage']=[ref for v in inputs for ref in v.get('lineage',[])];return out
    if atom=='A07':
        right=inputs[1] if len(inputs)>1 else bundle(get_asset(p.get('other_asset_id')));a=spatial(src);b=spatial(right)
        if len(a)*len(b)>250000:raise GeoError('CAPACITY','叠加候选对超过25万，请先裁剪范围',422)
        features=[]
        for f in a:
            fg=shape(f['geometry'])
            for q in b:
                g=fg.intersection(shape(q['geometry']))
                if not g.is_empty:features.append({'type':'Feature','id':str(f['id'])+'__'+str(q['id']),'properties':{**f['properties'],**{'right_'+k:v for k,v in q['properties'].items()},'_left_id':f['id'],'_right_id':q['id']},'geometry':mapping(g)})
        if len(features)>10000:raise GeoError('CAPACITY','叠加输出超过10000个对象，请缩小范围',422)
        out=finish(features,src);out['lineage']+=right['lineage'];return out
    if atom=='A08':
        if src.get('raster'):return raster_stats(src,p,get_asset)
        group=p.get('group_by');field=p.get('value_field');unit=str(p.get('unit',''))
        if field and not unit:raise GeoError('UNIT_REQUIRED','统计数值字段须填写单位',422)
        groups=defaultdict(list)
        for row in src['rows']:groups[str(row.get(group,'未分组')) if group else '全部'].append(row)
        rows=[]
        for key,items in sorted(groups.items()):
            values=[]
            for row in items:
                try:values.append(number(row.get(field),'指标'))
                except GeoError:pass
            rows.append({'group':key,'count':len(items),'valid_count':len(values) if field else len(items),'missing_count':len(items)-len(values) if field else 0,'sum':sum(values) if values else None,'mean':sum(values)/len(values) if values else None,'unit':unit or '个'})
        src['rows']=rows;src['metrics']={'record_count':sum(x['count'] for x in rows),'group_count':len(rows),'value_field':field or '数量','unit':unit or '个'};return src
    if atom=='A09':
        right=inputs[1] if len(inputs)>1 else bundle(get_asset(p.get('other_asset_id')))
        key=p.get('key','group');field=p.get('value_field','count')
        if not p.get('unit') or not p.get('before_period') or not p.get('after_period'):raise GeoError('COMPARISON_BASIS','请填写相同指标单位、前期与后期时段',422)
        if any(r.get(key) is None or str(r.get(key)).strip()=='' for r in src['rows']+right['rows']):raise GeoError('COMPARISON_KEY','时期对比键缺失，请选择两期都存在的对象字段',422)
        old={str(r.get(key)):r for r in src['rows']};new={str(r.get(key)):r for r in right['rows']};rows=[]
        if len(old)!=len(src['rows']) or len(new)!=len(right['rows']):raise GeoError('DUPLICATE_KEY','时期对比键重复',422)
        for k in sorted(set(old)|set(new)):
            row={key:k,'unit':p['unit'],'before_period':p['before_period'],'after_period':p['after_period']}
            try:
                a=number(old.get(k,{}).get(field),'前期');b=number(new.get(k,{}).get(field),'后期')
                row.update(before=a,after=b,difference=b-a,rate_pct=(b-a)/a*100 if a else None,note='前期为零，仅比较绝对差值' if a==0 else '')
            except GeoError:row.update(before=None,after=None,difference=None,rate_pct=None,note='指标缺失或无法匹配')
            rows.append(row)
        return {**src,'geojson':None,'rows':rows,'metrics':{'record_count':len(rows)},'lineage':src['lineage']+right['lineage']}
    if atom=='A10':
        field=p.get('field');threshold=number(p.get('threshold'),'阈值');op=p.get('operator','>=')
        operators={'>=':lambda a,b:a>=b,'>':lambda a,b:a>b,'<=':lambda a,b:a<=b,'<':lambda a,b:a<b,'==':lambda a,b:a==b}
        if op not in operators or not field:raise GeoError('RULE_PARAMETERS','请选择规则字段及比较符',422)
        for row in src['rows']:
            try:row['_rule_match']=operators[op](number(row.get(field),field),threshold);row['_rule_reason']=f'{field} {op} {threshold}'
            except GeoError:row['_rule_match']=None;row['_rule_reason']='指标缺失或非数值，待核查'
        if src.get('geojson'):
            byid={str(r.get('id')):r for r in src['rows']}
            for f in spatial(src):f['properties'].update({k:v for k,v in byid.get(str(f['id']),{}).items() if k.startswith('_rule')})
        src['metrics']={'record_count':len(src['rows']),'matched':sum(r['_rule_match'] is True for r in src['rows']),'unknown':sum(r['_rule_match'] is None for r in src['rows'])};return src
    if atom=='A11':return coverage(src,p,get_asset)
    if atom=='A13':
        from backend.workflows.platform_raster import spectral_index
        return spectral_index(src,p)
    if atom=='A12':return src
    raise GeoError('UNKNOWN_ATOM','未登记的能力不可执行',422)


def raster_stats(src,p,get_asset):
    import rasterio
    import numpy as np
    from rasterio.features import geometry_mask
    from rasterio.warp import transform_geom
    band=int(number(p.get('band',1),'波段',1,64));zones=bundle(get_asset(p['zones_asset_id'])) if p.get('zones_asset_id') else None
    with rasterio.open(src['_file']) as ds:
        if band>ds.count:raise GeoError('RASTER_BAND','波段不存在',422)
        if ds.width*ds.height>2_000_000:raise GeoError('RASTER_CAPACITY','本机流程统计上限200万像元，请先裁剪',422)
        data=ds.read(band,masked=True);valid=~np.ma.getmaskarray(data)&np.isfinite(data.data)
        rows=[]
        for zone in spatial(zones) if zones else [None]:
            inside=geometry_mask([transform_geom('EPSG:4326',ds.crs,zone['geometry'])],data.shape,ds.transform,invert=True) if zone else np.ones(data.shape,dtype=bool)
            mask=inside&valid;values=data.data[mask]
            rows.append({'id':zone['id'] if zone else '全部','count':int(inside.sum()),'valid_count':int(mask.sum()),'mean':float(values.mean()) if values.size else None,'sum':float(values.sum()) if values.size else None,'unit':p.get('unit','原产品单位'),'band':band})
    return {**src,'rows':rows,'metrics':{'zone_count':len(rows),'band':band},'geojson':zones.get('geojson') if zones else None,'warnings':['统计采用原生像元中心纳入法，NoData单独排除；有效比例不代表模型精度']}


def coverage(src,p,get_asset):
    from shapely.geometry import shape,mapping
    from shapely.ops import unary_union
    facilities=spatial(src);candidates=spatial(bundle(get_asset(p.get('candidates_asset_id'))));grids=spatial(bundle(get_asset(p.get('population_asset_id'))))
    restricted=spatial(bundle(get_asset(p['restriction_asset_id']))) if p.get('restriction_asset_id') else []
    if len(candidates)>100 or len(grids)>2000:raise GeoError('CAPACITY','本机方案比较上限100候选点、2000人口网格',422)
    distance=number(p.get('distance_m'),'距离（米）',1,100000);budget=number(p.get('budget'),'预算',0);crs=projection(facilities+candidates+grids)
    project=lambda f:reproject(f['geometry'],'EPSG:4326',crs)
    popfield=p.get('population_field','population');costfield=p.get('cost_field','cost')
    grid=[]
    for f in grids:
        value=number(f['properties'].get(popfield),'人口',0);geom=project(f)
        if geom.geom_type not in ('Polygon','MultiPolygon') or geom.area<=0:raise GeoError('POPULATION_GRID','人口数据须为无重叠面网格，人口按网格汇总',422)
        grid.append((geom,value))
    area=sum(g.area for g,_ in grid)
    if area-unary_union([g for g,_ in grid]).area>max(0.01,area*1e-7):raise GeoError('OVERLAPPING_GRID','人口网格存在重叠，须先消除重复统计范围',422)
    def population(g):
        return sum(value*(g.intersection(cell).area/cell.area if cell.area else int(g.covers(cell))) for cell,value in grid)
    base=unary_union([project(f).buffer(distance) for f in facilities]);blocked=unary_union([project(f) for f in restricted]);eligible=[];excluded=[]
    for f in candidates:
        try:
            cost=number(f['properties'].get(costfield),'候选费用',0);point=project(f)
            if point.geom_type!='Point' or not blocked.is_empty and blocked.intersects(point):raise GeoError('RESTRICTED','非候选点或落在限制区',422)
            eligible.append((str(f['id']),cost,point.buffer(distance)))
        except GeoError as e:excluded.append({'id':str(f['id']),'reason':e.message})
    rows=[];coverage_features=[]
    if not base.is_empty:coverage_features.append({'type':'Feature','id':'D','properties':{'strategy':'D','label':'现状覆盖'},'geometry':mapping(reproject(base,crs,'EPSG:4326'))})
    for strategy in ('A','B'):
        covered=base;spent=0;selected=[];remaining=list(eligible)
        while remaining:
            scored=[(i,c,g,population(g.difference(covered))) for i,c,g in remaining if spent+c<=budget]
            scored=[v for v in scored if v[3]>1e-9]
            if not scored:break
            if strategy=='A':scored.sort(key=lambda v:(-v[3],v[0]))
            else:scored.sort(key=lambda v:(0 if v[1]==0 else 1,-v[3] if v[1]==0 else -v[3]/v[1],v[0]))
            i,c,g,gain=scored[0];selected.append({'id':i,'cost':c,'added_population':gain});spent+=c;covered=covered.union(g);remaining=[v for v in remaining if v[0]!=i]
        if not covered.is_empty:coverage_features.append({'type':'Feature','id':strategy,'properties':{'strategy':strategy,'cost':spent,'selected_ids':', '.join(x['id'] for x in selected)},'geometry':mapping(reproject(covered,crs,'EPSG:4326'))})
        rows.append({'strategy':strategy,'cost':spent,'added_population':population(covered.difference(base)),'uncovered_population':max(0,sum(v for _,v in grid)-population(covered)),'selected_ids':', '.join(x['id'] for x in selected),'selection':selected})
    return {**src,'geojson':{'type':'FeatureCollection','features':coverage_features},'rows':rows,'lineage':src.get('lineage',[])+[{'id':p[k],'version':get_asset(p[k]).get('version',1)} for k in ('candidates_asset_id','population_asset_id','restriction_asset_id') if p.get(k)],'metrics':{'existing_population':population(base),'budget':budget,'distance_m':distance,'excluded_count':len(excluded)},'excluded':excluded,'warnings':['空间距离不代表通行时间；人口按网格相交面积均匀分摊；贪心策略不保证全局最优'],'comparison':True}
