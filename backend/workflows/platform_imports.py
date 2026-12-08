"""Bounded file decoding; confirmation and durable registration live in platform_services."""
import base64
import csv
import io
import json
import math
import struct
import zipfile
from pathlib import PurePosixPath
from backend.core.geo_services import GeoError, digest

FILE_LIMIT = 16 * 1024 * 1024
ROW_LIMIT = 10000


def fail(message):
    raise GeoError('IMPORT_VALIDATION', message, 422)


def unpack(body):
    name = str(body.get('filename', ''))[:180]
    if not name or '/' in name or '\\' in name: fail('请提供不含目录的文件名')
    try: raw = base64.b64decode(body.get('content', ''), validate=True)
    except Exception: fail('文件传输格式无效，请重新选择')
    if not raw or len(raw) > FILE_LIMIT: fail('文件须为1字节至16MiB；大文件请拆分')
    return name, raw


def tabular(headers, rows):
    headers = [str(v or '').strip() for v in headers]
    if not 1 <= len(headers) <= 80 or any(not h or len(h)>100 or h in ('__proto__','constructor','prototype') for h in headers): fail('列名须非空且不超过100字，最多80列')
    if len(headers) != len(set(headers)): fail('存在重复列名，请先修正')
    if not 1 <= len(rows) <= ROW_LIMIT: fail('须包含1至10000条记录')
    result=[]
    for index,row in enumerate(rows,2):
        values=[v.isoformat() if hasattr(v,'isoformat') else '' if v is None else str(v) for v in row]
        if len(values)>80 or any(len(v)>4000 for v in values):fail('单元格最多4000字，记录最多80列')
        result.append({'row':index,'values':values})
    return {'headers':headers,'rows':result}


def decode_file(name, raw, options):
    suffix=PurePosixPath(name).suffix.lower()
    if suffix=='.csv':
        try: records=list(csv.reader(io.StringIO(raw.decode(options.get('encoding','utf-8-sig'))),strict=True))
        except (ValueError,UnicodeError,LookupError,csv.Error):fail('CSV格式或编码无效，请核对UTF-8/GB18030')
        while records and not any(records[-1]):records.pop()
        if not records:fail('文件为空')
        return {'type':'table','document':tabular(records[0],records[1:])}
    if suffix=='.xlsx':
        from openpyxl import load_workbook
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if sum(i.file_size for i in z.infolist())>80*1024*1024:fail('工作簿解压后超过80MiB')
            book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
            sheet=str(options.get('sheet') or book.sheetnames[0])
            if sheet not in book.sheetnames:fail('工作表不存在')
            ws=book[sheet]
            if ws.max_row>ROW_LIMIT+1 or ws.max_column>80:fail('工作表超过10000行或80列')
            rows=list(ws.values);names=list(book.sheetnames);book.close()
            return {'type':'table','document':tabular(rows[0],rows[1:]),'sheets':names,'sheet':sheet,'note':'公式作为原始文本保留，不执行或用缓存结果代替'}
        except GeoError:raise
        except Exception:fail('Excel文件无法读取，请检查工作表及文件完整性')
    if suffix in ('.geojson','.json'):
        try: geo=json.loads(raw.decode('utf-8-sig'),parse_constant=lambda _:fail('不接受非有限数值'))
        except (ValueError,UnicodeError):fail('GeoJSON文件无效')
        declared=geo.get('crs',{}).get('properties',{}).get('name') if isinstance(geo,dict) else None
        if declared:
            from rasterio.crs import CRS
            try:
                if options.get('crs') and CRS.from_user_input(declared)!=CRS.from_user_input(options['crs']):fail('文件声明坐标系与选择不一致，请核对后重新检查')
            except GeoError:raise
            except Exception:fail('文件声明坐标系无法识别')
        return spatial(geo,declared or options.get('crs') or 'EPSG:4326')
    if suffix=='.zip':return shapefile(raw,options)
    if suffix in ('.tif','.tiff'):
        try:
            import rasterio
            from rasterio.io import MemoryFile
            with MemoryFile(raw) as memory, memory.open() as src:
                if src.crs is None:fail('栅格缺少坐标系')
                if src.width*src.height>20_000_000:fail('本机栅格上限2000万像元，需先裁剪')
                return {'type':'raster','raster':{'width':src.width,'height':src.height,'bands':src.count,'crs':str(src.crs),'bounds':list(src.bounds),'resolution':list(src.res),'nodata':src.nodata if src.nodata is None or math.isfinite(src.nodata) else None,'dtype':src.dtypes[0]},'note':'保留原生栅格；通过结果预览查看缩略图，定量分析沿用原格网'}
        except GeoError:raise
        except Exception:fail('GeoTIFF/COG无法读取或本机栅格依赖未就绪')
    if suffix in ('.pdf','.png','.jpg','.jpeg','.docx'):
        if suffix=='.pdf' and not raw.startswith(b'%PDF-'):fail('PDF文件头无效')
        if suffix=='.docx':
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    if 'word/document.xml' not in z.namelist() or any('vbaProject' in x for x in z.namelist()):fail('仅接受无宏DOCX附件')
            except zipfile.BadZipFile:fail('Word文件无效')
        if suffix in ('.png','.jpg','.jpeg'):
            try:
                from PIL import Image
                im=Image.open(io.BytesIO(raw));im.verify()
            except Exception:fail('图片格式无效')
        return {'type':'attachment','note':'附件预览不代表业务核验，不自动提取指标'}
    fail('支持CSV、XLSX、GeoJSON、Shapefile ZIP、GeoTIFF/COG及成果附件PDF/PNG/JPEG/DOCX')


def spatial(geo, crs):
    if not isinstance(geo,dict) or geo.get('type')!='FeatureCollection' or not isinstance(geo.get('features'),list):fail('空间文件须为FeatureCollection')
    if not 1<=len(geo['features'])<=ROW_LIMIT:fail('本机空间文件须为1至10000个要素')
    from shapely.geometry import shape, mapping
    from rasterio.warp import transform_geom
    from rasterio.crs import CRS
    try:source=CRS.from_user_input(crs)
    except Exception:fail('无法识别坐标系，请填写有效EPSG编码')
    valid=[];issues=[];ids=set()
    for i,f in enumerate(geo['features'],1):
        try:
            if not isinstance(f,dict):raise ValueError('要素格式无效')
            geom=f.get('geometry');props=f.get('properties') or {};ident=str(f.get('id',props.get('id',f'row-{i}')))
            if not isinstance(props,dict) or len(props)>80:raise ValueError('属性格式无效或超过80列')
            if ident in ids:raise ValueError('对象ID重复')
            if source!=CRS.from_epsg(4326):geom=transform_geom(source,'EPSG:4326',geom)
            g=shape(geom)
            if g.is_empty or not g.is_valid or g.geom_type not in ('Point','MultiPoint','LineString','MultiLineString','Polygon','MultiPolygon'):raise ValueError('几何为空、无效或类型不支持')
            box=g.bounds
            if not all(math.isfinite(v) for v in box) or box[0]<-180 or box[2]>180 or box[1]<-85 or box[3]>85:raise ValueError('坐标超出地图范围')
            valid.append({'type':'Feature','id':ident,'properties':props,'geometry':mapping(g)});ids.add(ident)
        except Exception as e:issues.append({'row':i,'message':str(e)[:100]})
    return {'type':'vector','geojson':{'type':'FeatureCollection','features':valid},'issues':issues,'source_count':len(geo['features']),'original_crs':str(source),'crs':'EPSG:4326','conversion':'GDAL坐标转换' if source!=CRS.from_epsg(4326) else '原始WGS84'}


def shapefile(raw,options):
    """Read ordinary 2D Point/Polyline/Polygon SHP and DBF without executing uploads."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos=z.infolist()
            if len(infos)>100 or sum(i.file_size for i in infos)>80*1024*1024:fail('压缩包文件过多或展开超过80MiB')
            if any(i.flag_bits&1 or '..' in PurePosixPath(i.filename).parts or i.filename.startswith('/') for i in infos):fail('不接受加密文件或越界目录')
            files={i.filename.lower():z.read(i) for i in infos if not i.is_dir()}
        shp=[n for n in files if n.endswith('.shp')]
        if len(shp)!=1:fail('每次导入一组同名Shapefile')
        stem=shp[0][:-4]
        if any(stem+x not in files for x in ('.shx','.dbf','.prj')):fail('须包含同名.shp、.shx、.dbf、.prj')
        encoding=options.get('encoding') or files.get(stem+'.cpg',b'utf-8').decode('ascii').strip()
        db=files[stem+'.dbf'];count=struct.unpack_from('<I',db,4)[0];hlen,rlen=struct.unpack_from('<HH',db,8)
        if count>ROW_LIMIT or hlen+rlen*count>len(db):fail('DBF行数或长度无效')
        fields=[];p=32
        while p<hlen and db[p]!=13:
            fields.append((db[p:p+11].split(b'\0')[0].decode(encoding),chr(db[p+11]),db[p+16]));p+=32
        attributes=[]
        for i in range(count):
            row=db[hlen+i*rlen:hlen+(i+1)*rlen];offset=1;record={}
            if row[:1]==b'*':fail('DBF包含已删除记录，请清理后导入以保持几何对应')
            for name,kind,size in fields:
                value=row[offset:offset+size].decode(encoding).strip();offset+=size
                record[name]=float(value) if kind in ('N','F') and value else value
            attributes.append(record)
        data=files[shp[0]];pos=100;features=[]
        while pos<len(data):
            size=struct.unpack_from('>I',data,pos+4)[0]*2;record=data[pos+8:pos+8+size];pos+=8+size
            kind=struct.unpack_from('<I',record)[0]
            if kind==1:geom={'type':'Point','coordinates':list(struct.unpack_from('<dd',record,4))}
            elif kind in (3,5):
                np,nt=struct.unpack_from('<II',record,36)
                if nt>100000 or np>10000:fail('单要素顶点过多')
                starts=list(struct.unpack_from('<'+'I'*np,record,44))+[nt]
                coords=[list(struct.unpack_from('<dd',record,44+4*np+16*j)) for j in range(nt)]
                rings=[coords[starts[j]:starts[j+1]] for j in range(np)]
                if kind==3:geom={'type':'MultiLineString','coordinates':rings}
                else:
                    from shapely.geometry import Polygon, mapping
                    # Even/odd nesting handles shells and holes independently of winding.
                    polys=[Polygon(r) for r in rings];parents=[]
                    for j,poly in enumerate(polys):
                        enclosing=[k for k,p in enumerate(polys) if k!=j and p.area>poly.area and p.contains(poly)]
                        parents.append(min(enclosing,key=lambda k:polys[k].area) if enclosing else None)
                    def depth(j):return 0 if parents[j] is None else 1+depth(parents[j])
                    shells=[Polygon(rings[j],[rings[k] for k in range(np) if parents[k]==j and depth(k)%2]) for j in range(np) if depth(j)%2==0]
                    from shapely.geometry import MultiPolygon
                    geom=mapping(shells[0] if len(shells)==1 else MultiPolygon(shells))
            else:fail('目前接受二维点、线、面；请将Z/M或空几何另存为二维GeoJSON')
            features.append({'type':'Feature','id':f'row-{len(features)+1}','geometry':geom,'properties':attributes[len(features)]})
        if len(features)!=len(attributes):fail('SHP与DBF记录数不一致')
        return spatial({'type':'FeatureCollection','features':features},files[stem+'.prj'].decode('utf-8-sig'))
    except GeoError:raise
    except Exception:fail('Shapefile内容、编码或坐标系无效，请核对文件配套关系')


def map_table(document,mapping,crs="EPSG:4326"):
    headers=document['headers'];features=[];issues=[];seen=set()
    lon=mapping.get('longitude');lat=mapping.get('latitude');ident=mapping.get('id')
    if not lon and not lat:return None,[]
    if not lon or not lat:fail('经度、纬度须同时选择，或同时留空')
    from rasterio.warp import transform
    from rasterio.crs import CRS
    try:source=CRS.from_user_input(crs)
    except Exception:fail('源坐标系无效')
    if ident and ident not in headers:fail('编号字段不存在')
    if lon not in headers or lat not in headers or lon==lat:fail('经纬度字段无效')
    for row in document['rows']:
        try:
            if len(row['values'])!=len(headers):raise ValueError('列数与表头不一致')
            props=dict(zip(headers,row['values']));x=float(props[lon]);y=float(props[lat])
            if source!=CRS.from_epsg(4326):
                xx,yy=transform(source,'EPSG:4326',[x],[y]);x,y=xx[0],yy[0]
            if not math.isfinite(x+y) or not(-180<=x<=180 and -85<=y<=85):raise ValueError('坐标超出范围')
            rid=str(props.get(ident) or f"row-{row['row']}")
            if rid in seen:raise ValueError('对象ID重复')
            seen.add(rid);props['_source_row']=row['row']
            features.append({'type':'Feature','id':rid,'properties':props,'geometry':{'type':'Point','coordinates':[x,y]}})
        except (ValueError,TypeError) as e:issues.append({'row':row['row'],'message':str(e)})
    return {'type':'FeatureCollection','features':features},issues
