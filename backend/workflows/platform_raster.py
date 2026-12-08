"""Native-grid spectral products from explicitly declared band roles.

The workbench passes a frozen, project-authorized source bundle. This module
does not discover files, infer band meanings, fetch imagery or call a model.
"""
import copy
import hashlib
import math
import uuid
from pathlib import Path

from backend.core.geo_services import GeoError

MAX_PIXELS = 2_000_000
MAX_CLIP_SAMPLES = 8_000_000
INDICES = {
    'NDVI': ('nir_band', 'red_band', '(NIR - RED) / (NIR + RED)'),
    'NDWI': ('green_band', 'nir_band', '(GREEN - NIR) / (GREEN + NIR)'),
    'NDBI': ('swir_band', 'nir_band', '(SWIR - NIR) / (SWIR + NIR)'),
}


def fail(code, message):
    raise GeoError(code, message, 422)


def _source(src):
    if not src.get('raster') or not src.get('_file'):
        fail('RASTER_INPUT_REQUIRED', '光谱计算需要已登记的多波段栅格，矢量边界、底图和表格不能代替影像像元。')
    path = Path(src['_file'])
    if not path.is_file():
        fail('RASTER_SOURCE_MISSING', '输入影像文件已不可用，请重新导入并核对版本。')
    return path


def _band(value, name, count):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or int(value) != value or not 1 <= value <= count:
        fail('RASTER_BAND_MAPPING', name + '须明确填写影像中实际存在的整数波段编号（从1开始），不能自动推测光谱含义。')
    return int(value)


def _finite(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        fail('RASTER_CALIBRATION', label + '须为有限数值。')
    return float(value)


def _metadata(ds):
    return {'width': ds.width, 'height': ds.height, 'bands': ds.count,
            'crs': str(ds.crs), 'bounds': list(ds.bounds), 'resolution': list(ds.res),
            'nodata': ds.nodata if ds.nodata is None or math.isfinite(ds.nodata) else None,
            'nodata_encoding': 'NaN' if ds.nodata is not None and math.isnan(ds.nodata) else 'numeric',
            'dtype': ds.dtypes[0]}


def spectral_index(src, params):
    import numpy as np
    import rasterio
    p = params or {}
    index = str(p.get('index') or '').upper()
    if index not in INDICES:
        fail('SPECTRAL_INDEX_REQUIRED', '请选择已登记的NDVI、NDWI或NDBI指数。')
    positive_key, negative_key, formula = INDICES[index]
    source = _source(src)
    target = source.parent / ('spectral_' + uuid.uuid4().hex + '.tif')
    try:
        with rasterio.open(source) as ds:
            if ds.crs is None:
                fail('RASTER_CRS_REQUIRED', '影像缺少空间参考，无法生产可配准成果。')
            if ds.width * ds.height > MAX_PIXELS:
                fail('RASTER_CAPACITY', '本机光谱生产上限200万像元，请先按范围裁剪。')
            positive_band = _band(p.get(positive_key), positive_key, ds.count)
            negative_band = _band(p.get(negative_key), negative_key, ds.count)
            if positive_band == negative_band:
                fail('RASTER_BAND_MAPPING', '指数的两个光谱角色须对应不同波段，请核对影像说明。')
            explicit_scale = p.get('scale') is not None and p.get('scale') != ''
            explicit_offset = p.get('offset') is not None and p.get('offset') != ''
            calibration = {}
            arrays = []
            valid = np.ones((ds.height, ds.width), dtype=bool)
            for key, band in ((positive_key, positive_band), (negative_key, negative_band)):
                scale = _finite(p['scale'] if explicit_scale else ds.scales[band - 1], '比例系数')
                offset = _finite(p['offset'] if explicit_offset else ds.offsets[band - 1], '偏移量')
                if scale <= 0:
                    fail('RASTER_CALIBRATION', '比例系数须大于零；不接受零系数或未经说明的反向定标。')
                raw = ds.read(band, masked=True).astype('float64')
                with np.errstate(over='ignore', invalid='ignore'):
                    values = raw.data * scale + offset
                valid &= ~np.ma.getmaskarray(raw) & np.isfinite(values)
                arrays.append(values)
                calibration[key] = {'band': band, 'scale': scale, 'offset': offset,
                                    'scale_source': 'request' if explicit_scale else 'source_metadata',
                                    'offset_source': 'request' if explicit_offset else 'source_metadata'}
            numerator = arrays[0] - arrays[1]
            denominator = arrays[0] + arrays[1]
            zero_denominator = valid & (denominator == 0)
            mask = valid & np.isfinite(numerator) & np.isfinite(denominator) & (denominator != 0)
            output = np.full((ds.height, ds.width), np.nan, dtype='float32')
            with np.errstate(over='ignore', invalid='ignore', divide='ignore'):
                output[mask] = (numerator[mask] / denominator[mask]).astype('float32')
            mask &= np.isfinite(output)
            output[~mask] = np.nan
            values = output[mask].astype('float64')
            if not values.size:
                fail('RASTER_NO_VALID_PIXELS', '所选波段没有可计算像元；请核对NoData、掩膜、范围及零分母情况。')
            profile = {'driver': 'GTiff', 'width': ds.width, 'height': ds.height,
                       'count': 1, 'dtype': 'float32', 'crs': ds.crs, 'transform': ds.transform,
                       'nodata': float('nan'), 'compress': 'deflate', 'predictor': 3}
            with rasterio.open(target, 'w', **profile) as dst:
                dst.write(output, 1)
                dst.set_band_description(1, index)
                dst.update_tags(index=index, formula=formula, source_sha256=str(src.get('lineage', [{}])[0].get('sha256') or ''),
                                processing='native-grid; explicit-band-roles; nodata-and-zero-denominator-excluded')
            total = ds.width * ds.height
        with rasterio.open(target) as product:
            raster = {**_metadata(product), 'index': index, 'unit': '指数（无量纲）',
                      'formula': formula, 'preview_range': [-1, 1]}
        try:
            raster.update(map_descriptor(target))
        except GeoError as error:
            raster['map_unavailable'] = error.message
        stats = {'index': index, 'valid_count': int(values.size), 'invalid_count': int(total - values.size),
                 'pixel_count': total, 'zero_denominator_count': int(zero_denominator.sum()),
                 'mean': float(values.mean()), 'min': float(values.min()), 'max': float(values.max()),
                 'std': float(values.std()), 'outside_nominal_range': int(((values < -1) | (values > 1)).sum()),
                 'unit': '指数（无量纲）'}
        warnings = list(src.get('warnings') or []) + [
            '按声明的光谱波段和定标参数在原格网计算；NoData、非有限值和零分母像元已排除。',
            '指数不能直接认定作物类别、产量或灾损；请核对反射率处理、云掩膜及业务适用范围。',
            '预览色带固定为-1至1；超出色带的实测值仍保留在GeoTIFF及统计中。']
        out = {**copy.deepcopy(src), 'geojson': None, 'rows': [stats], 'metrics': dict(stats),
               '_file': str(target), 'filename': index + '_' + source.stem + '.tif', 'raster': raster,
               'warnings': warnings, 'product_sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
               'spectral_provenance': {'algorithm': 'normalized-difference-v1', 'index': index, 'formula': formula,
                   'bands': calibration, 'native_grid': True, 'source_filename': src.get('filename'),
                   'source_lineage': copy.deepcopy(src.get('lineage') or []),
                   'scope': copy.deepcopy(src.get('raster_scope'))}}
        render_preview(target, index)
        return out
    except Exception:
        target.unlink(missing_ok=True)
        target.with_suffix('.png').unlink(missing_ok=True)
        raise


def clip_raster(src, bbox):
    """Crop to the WGS84 selection, preserving the native projection and grid."""
    import numpy as np
    import rasterio
    from rasterio.features import geometry_mask, geometry_window
    from rasterio.warp import transform_geom
    from shapely.geometry import box, mapping
    from rasterio.errors import WindowError
    source = _source(src)
    if not isinstance(bbox, list) or len(bbox) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in bbox) or not (-180 <= bbox[0] < bbox[2] <= 180 and -90 <= bbox[1] < bbox[3] <= 90):
        fail('RANGE_REQUIRED', '请明确有效的WGS84西、南、东、北范围。')
    target = source.parent / ('raster_clip_' + uuid.uuid4().hex + '.tif')
    try:
        with rasterio.open(source) as ds:
            if ds.crs is None:
                fail('RASTER_CRS_REQUIRED', '影像缺少空间参考，无法按范围裁剪。')
            geometry = transform_geom('EPSG:4326', ds.crs, mapping(box(*bbox)))
            try:
                window = geometry_window(ds, [geometry])
            except WindowError:
                fail('RASTER_SCOPE_EMPTY', '所选范围与输入影像不相交，请重新选择范围。')
            width, height = int(window.width), int(window.height)
            if width * height > MAX_PIXELS or width * height * ds.count > MAX_CLIP_SAMPLES:
                fail('RASTER_CAPACITY', '裁剪范围仍超过本机容量（200万像元、800万波段采样值），请缩小范围。')
            transform = ds.window_transform(window)
            inside = geometry_mask([geometry], (height, width), transform, invert=True, all_touched=False)
            if not inside.any():
                fail('RASTER_SCOPE_EMPTY', '所选范围未覆盖任何原生像元中心，请扩大范围。')
            raw = ds.read(window=window, masked=True).astype('float64')
            invalid = np.ma.getmaskarray(raw) | ~np.isfinite(raw.data) | ~inside[None, :, :]
            data = np.where(invalid, np.nan, raw.data)
            if not np.isfinite(data).any():
                fail('RASTER_NO_VALID_PIXELS', '所选范围内没有有效影像像元。')
            with rasterio.open(target, 'w', driver='GTiff', width=width, height=height,
                               count=ds.count, dtype='float64', crs=ds.crs, transform=transform,
                               nodata=float('nan'), compress='deflate', predictor=3) as dst:
                dst.write(data)
                dst.scales = ds.scales
                dst.offsets = ds.offsets
                dst.descriptions = ds.descriptions
                dst.update_tags(**ds.tags())
                dst.update_tags(scope_crs='EPSG:4326', scope_bbox=','.join(str(v) for v in bbox),
                                scope_rule='native pixel centers inside the selected geometry')
        with rasterio.open(target) as ds:
            raster = {**{k: copy.deepcopy(src['raster'][k]) for k in ('index', 'unit', 'formula', 'preview_range') if k in src['raster']}, **_metadata(ds)}
        scope = {'bbox': list(bbox), 'crs': 'EPSG:4326', 'rule': 'pixel_center'}
        out = {**copy.deepcopy(src), '_file': str(target), 'filename': '裁剪_' + str(src.get('filename') or source.name),
                'geojson': None, 'raster': raster, 'rows': [],
                'product_sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
                'metrics': {'pixel_count': width * height, 'selected_pixel_count': int(inside.sum())},
                'raster_scope': scope,
                'warnings': list(src.get('warnings') or []) + ['按所选范围的原生像元中心裁剪；输出保留源投影、像元对齐与各波段定标参数。']}
        if out.get('spectral_provenance'):
            out['spectral_provenance']['scope'] = copy.deepcopy(scope)
        if raster.get('index'):
            try:
                raster.update(map_descriptor(target))
            except GeoError as error:
                raster['map_unavailable'] = error.message
        return out
    except Exception:
        target.unlink(missing_ok=True)
        raise


def _rgba(values, valid, index):
    import numpy as np
    t = np.clip((np.nan_to_num(values) + 1) / 2, 0, 1)
    # Fixed values and explicit color endpoints make cross-run previews comparable.
    stops = np.array([[36, 76, 112], [237, 224, 168], [35, 125, 72]] if index == 'NDVI'
                     else [[164, 114, 70], [237, 235, 211], [40, 118, 171]] if index == 'NDWI'
                     else [[40, 115, 112], [235, 232, 214], [174, 92, 69]], dtype='float64')
    rgba = np.zeros((*values.shape, 4), dtype='uint8')
    for c in range(3):
        rgba[:, :, c] = np.interp(t, [0, .5, 1], stops[:, c]).astype('uint8')
    rgba[:, :, 3] = np.where(valid, 255, 0)
    return rgba


def _write_png(target, rgba):
    from PIL import Image
    temporary = target.with_name(target.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        Image.fromarray(rgba).save(temporary, format='PNG')
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def render_preview(path, index):
    """Return a native-grid thumbnail; this PNG must not be used as a map layer."""
    import numpy as np
    import rasterio
    path = Path(path)
    index = str(index).upper()
    if index not in INDICES:
        fail('SPECTRAL_INDEX_REQUIRED', '指数预览类型不支持。')
    target = path.with_suffix('.png')
    if target.is_file():
        return target
    with rasterio.open(path) as ds:
        ratio = min(1, 900 / max(ds.width, ds.height))
        a = ds.read(1, out_shape=(max(1, int(ds.height * ratio)), max(1, int(ds.width * ratio))), masked=True)
        valid = ~np.ma.getmaskarray(a) & np.isfinite(a.data)
        return _write_png(target, _rgba(a.data, valid, index))


def _map_grid(ds):
    from rasterio.warp import transform_bounds
    from rasterio.transform import from_bounds
    if ds.crs is None:
        fail('RASTER_MAP_CRS', '影像缺少空间参考，不能上图。')
    try:
        west, south, east, north = transform_bounds(ds.crs, 'EPSG:4326', *ds.bounds, densify_pts=21)
    except Exception:
        fail('RASTER_MAP_CRS', '影像范围暂不能转换到地图坐标，请下载原生GeoTIFF核查。')
    if any(not math.isfinite(v) for v in (west, south, east, north)) or not (-180 <= west < east <= 180) or east - west > 180:
        fail('RASTER_MAP_DATELINE', '当前地图叠加不支持跨日期线或超过半球的栅格范围，请下载原生GeoTIFF。')
    if not (-85.0511287798066 < south < north < 85.0511287798066):
        fail('RASTER_MAP_LATITUDE', '影像超出Web Mercator地图纬度范围，原生GeoTIFF仍可下载。')
    projected = transform_bounds('EPSG:4326', 'EPSG:3857', west, south, east, north, densify_pts=21)
    size_x, size_y = projected[2] - projected[0], projected[3] - projected[1]
    maximum = min(900, max(ds.width, ds.height))
    width = max(1, round(maximum * size_x / max(size_x, size_y)))
    height = max(1, round(maximum * size_y / max(size_x, size_y)))
    transform = from_bounds(*projected, width, height)
    # These bounds are derived from the exact destination rectangle, rather
    # than attaching the source's bounding box to an unrelated projected PNG.
    bounds = list(transform_bounds('EPSG:3857', 'EPSG:4326', *projected, densify_pts=21))
    return width, height, transform, bounds


def map_descriptor(path):
    """Metadata of the exact EPSG:3857 PNG destination grid."""
    import rasterio
    with rasterio.open(path) as ds:
        width, height, _, bounds = _map_grid(ds)
    return {'map_bounds': bounds, 'map_projection': 'EPSG:3857',
            'map_width': width, 'map_height': height,
            'map_resampling': 'nearest', 'map_note': '地图仅显示最长900像素预览；定量值以原生GeoTIFF为准。'}


def map_preview(path, index):
    """Reproject actual pixels to the standard map grid with transparent NoData."""
    import numpy as np
    import rasterio
    from rasterio.warp import reproject, Resampling
    path = Path(path)
    index = str(index).upper()
    if index not in INDICES:
        fail('SPECTRAL_INDEX_REQUIRED', '指数地图预览类型不支持。')
    target = path.with_name(path.stem + '_map.png')
    with rasterio.open(path) as ds:
        width, height, transform, _ = _map_grid(ds)
        if target.is_file():
            return target
        values = np.full((height, width), np.nan, dtype='float32')
        reproject(source=rasterio.band(ds, 1), destination=values,
                  src_transform=ds.transform, src_crs=ds.crs, src_nodata=ds.nodata,
                  dst_transform=transform, dst_crs='EPSG:3857', dst_nodata=float('nan'),
                  resampling=Resampling.nearest)
        return _write_png(target, _rgba(values, np.isfinite(values), index))
