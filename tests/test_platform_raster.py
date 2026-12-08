"""Exact numerical and spatial checks over explicitly synthetic raster fixtures."""
import base64
import hashlib
import json
import tempfile
import time
import unittest
import uuid
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds

from backend.core.geo_services import GeoError
from backend.workflows.platform_engine import execute, bundle
from backend.workflows.platform_raster import render_preview, map_preview, map_descriptor


class SpectralOperatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / 'synthetic-multiband.tif'
        red = np.array([[1, 2, 0], [-9999, 2, 1]], dtype='float32')
        nir = np.array([[3, 2, 0], [4, -9999, -1]], dtype='float32')
        green = np.array([[2, 4, 1], [1, 1, 1]], dtype='float32')
        swir = np.array([[6, 1, 3], [1, 1, 1]], dtype='float32')
        self.data = np.stack([red, nir, green, swir])
        self.transform = from_origin(113, 30.006, .002, .002)
        with rasterio.open(self.path, 'w', driver='GTiff', width=3, height=2, count=4,
                           dtype='float32', nodata=-9999, crs='EPSG:4326', transform=self.transform) as ds:
            ds.write(self.data)
        self.asset = {'id': 'synthetic-image', 'version': 7, 'sha256': hashlib.sha256(self.path.read_bytes()).hexdigest(),
                      'filename': self.path.name, '_file': str(self.path), 'raster': {'bands': 4, 'crs': 'EPSG:4326'}}
        self.src = bundle(self.asset)

    def tearDown(self):
        self.tmp.cleanup()

    def run_index(self, params, src=None):
        return execute('A13', [src or self.src], params, lambda ident: self.asset)

    def test_ndvi_exact_values_nodata_and_zero_denominator(self):
        out = self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2})
        with rasterio.open(out['_file']) as ds:
            arr = ds.read(1, masked=True)
            self.assertEqual(ds.crs.to_epsg(), 4326)
            self.assertEqual(ds.transform, self.transform)
            self.assertEqual(ds.count, 1)
            self.assertEqual(ds.descriptions, ('NDVI',))
            np.testing.assert_allclose(arr.compressed(), [.5, 0])
            self.assertEqual(int(np.ma.getmaskarray(arr).sum()), 4)
        self.assertEqual(out['metrics']['valid_count'], 2)
        self.assertEqual(out['metrics']['invalid_count'], 4)
        self.assertEqual(out['metrics']['zero_denominator_count'], 2)
        self.assertAlmostEqual(out['metrics']['mean'], .25)
        self.assertEqual(out['lineage'], self.src['lineage'])
        self.assertEqual(out['spectral_provenance']['source_lineage'][0]['version'], 7)
        self.assertIsNone(out['geojson'])  # The footprint must not pretend to be pixel results.
        self.assertNotEqual(out['_file'], self.src['_file'])
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), self.asset['sha256'])
        json.dumps(out, allow_nan=False)

    def test_all_registered_normalized_difference_indices(self):
        for params, expected in [({'index': 'NDWI', 'green_band': 3, 'nir_band': 2}, -.2),
                                 ({'index': 'NDBI', 'swir_band': 4, 'nir_band': 2}, 1 / 3)]:
            with self.subTest(index=params['index']):
                out = self.run_index(params)
                with rasterio.open(out['_file']) as ds:
                    self.assertAlmostEqual(float(ds.read(1)[0, 0]), expected, places=6)

    def test_requires_explicit_distinct_integral_existing_band_roles(self):
        for params in [{'index': 'NDVI'}, {'index': 'NDVI', 'red_band': 1, 'nir_band': 8},
                       {'index': 'NDVI', 'red_band': 1, 'nir_band': 1},
                       {'index': 'NDVI', 'red_band': 1.5, 'nir_band': 2},
                       {'index': 'NDVI', 'red_band': True, 'nir_band': 2},
                       {'index': 'NDVI', 'red_band': '1', 'nir_band': 2}, {'index': 'FAKE'}]:
            with self.subTest(params=params), self.assertRaises(GeoError):
                self.run_index(params)
        self.assertEqual(list(self.root.glob('spectral_*')), [])

    def test_source_scale_and_offset_are_applied_per_band(self):
        with rasterio.open(self.path, 'r+') as ds:
            ds.scales = (.1, .2, 1, 1)
            ds.offsets = (-.1, -.2, 0, 0)
        out = self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2})
        with rasterio.open(out['_file']) as ds:
            arr = ds.read(1)
            self.assertAlmostEqual(float(arr[0, 0]), 1)
            self.assertAlmostEqual(float(arr[0, 1]), 1 / 3, places=6)
        self.assertEqual(out['spectral_provenance']['bands']['nir_band']['scale'], .2)
        self.assertEqual(out['spectral_provenance']['bands']['red_band']['offset'], -.1)

    def test_explicit_calibration_changes_computation_and_is_recorded(self):
        out = self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2, 'scale': .1, 'offset': -.05})
        with rasterio.open(out['_file']) as ds:
            self.assertAlmostEqual(float(ds.read(1)[0, 0]), 2 / 3, places=6)
        self.assertEqual(out['spectral_provenance']['bands']['red_band']['offset_source'], 'request')
        for scale in (0, -1, float('nan'), True):
            with self.subTest(scale=scale), self.assertRaises(GeoError):
                self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2, 'scale': scale})

    def test_rejects_all_invalid_pixels_without_leaving_output(self):
        with rasterio.open(self.path, 'r+') as ds:
            ds.write(np.zeros_like(self.data))
        with self.assertRaises(GeoError) as error:
            self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2})
        self.assertEqual(error.exception.code, 'RASTER_NO_VALID_PIXELS')
        self.assertEqual(list(self.root.glob('spectral_*')), [])

    def test_png_is_real_transparent_preview_and_can_be_regenerated(self):
        from PIL import Image
        out = self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2})
        png = render_preview(out['_file'], 'NDVI')
        self.assertEqual(png.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
        with Image.open(png) as image:
            self.assertEqual(image.size, (3, 2))
            self.assertEqual(image.getpixel((0, 1))[3], 0)
            self.assertEqual(image.getpixel((0, 0))[3], 255)
        png.unlink()
        self.assertTrue(render_preview(out['_file'], 'NDVI').is_file())

    def test_raster_clip_preserves_grid_calibration_and_enforces_scope(self):
        with rasterio.open(self.path, 'r+') as ds:
            ds.scales = (.1, .2, 1, 1)
            ds.offsets = (-.1, -.2, 0, 0)
        bbox = [113, 30.004, 113.004, 30.006]
        crop = execute('A04', [self.src], {'bbox': bbox}, lambda ident: self.asset)
        with rasterio.open(crop['_file']) as ds:
            self.assertEqual((ds.width, ds.height), (2, 1))
            self.assertEqual(ds.transform, self.transform)
            self.assertEqual(ds.scales[:2], (.1, .2))
            self.assertEqual(ds.offsets[:2], (-.1, -.2))
            np.testing.assert_allclose(ds.read(1), [[1, 2]])
        out = self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2}, crop)
        self.assertEqual(out['metrics']['pixel_count'], 2)
        self.assertEqual(out['spectral_provenance']['scope']['bbox'], bbox)

    def test_raster_clip_does_not_silently_ignore_nonoverlap(self):
        with self.assertRaises(GeoError) as error:
            execute('A04', [self.src], {'bbox': [120, 40, 121, 41]}, lambda ident: self.asset)
        self.assertEqual(error.exception.code, 'RASTER_SCOPE_EMPTY')

    def test_projected_source_keeps_crs_and_native_grid(self):
        with rasterio.open(self.path, 'w', driver='GTiff', width=3, height=2, count=4,
                           dtype='float32', nodata=-9999, crs='EPSG:3857', transform=from_origin(0, 2000, 1000, 1000)) as ds:
            ds.write(self.data)
        bbox = list(transform_bounds('EPSG:3857', 'EPSG:4326', 0, 1000, 2000, 2000))
        crop = execute('A04', [self.src], {'bbox': bbox}, lambda ident: self.asset)
        out = self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2}, crop)
        with rasterio.open(out['_file']) as ds:
            self.assertEqual(ds.crs.to_epsg(), 3857)
            self.assertEqual(ds.res, (1000, 1000))
            self.assertEqual(out['metrics']['valid_count'], 2)

    def test_map_preview_uses_projected_grid_and_matching_lat_lon_bounds(self):
        from PIL import Image
        with rasterio.open(self.path, 'w', driver='GTiff', width=3, height=2, count=4,
                           dtype='float32', nodata=-9999, crs='EPSG:3857', transform=from_origin(0, 2000, 1000, 1000)) as ds:
            ds.write(self.data)
        out = self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2})
        meta = map_descriptor(out['_file'])
        self.assertEqual(meta['map_projection'], 'EPSG:3857')
        self.assertEqual((meta['map_width'], meta['map_height']), (3, 2))
        expected = transform_bounds('EPSG:3857', 'EPSG:4326', 0, 0, 3000, 2000)
        np.testing.assert_allclose(meta['map_bounds'], expected, atol=1e-10)
        self.assertEqual(meta['map_bounds'], out['raster']['map_bounds'])
        png = map_preview(out['_file'], 'NDVI')
        self.assertNotEqual(png, render_preview(out['_file'], 'NDVI'))
        with Image.open(png) as image:
            self.assertEqual(image.size, (3, 2))
            self.assertEqual(image.getpixel((0, 1))[3], 0)
            self.assertEqual(image.getpixel((0, 0))[3], 255)
            self.assertNotEqual(image.getpixel((0, 0)), image.getpixel((1, 0)))

    def test_dateline_and_polar_products_remain_downloadable_but_cannot_be_mapped(self):
        for origin, code in [((179.999, 30), 'RASTER_MAP_DATELINE'), ((113, 86), 'RASTER_MAP_LATITUDE')]:
            with self.subTest(origin=origin):
                with rasterio.open(self.path, 'w', driver='GTiff', width=3, height=2, count=4,
                                   dtype='float32', nodata=-9999, crs='EPSG:4326', transform=from_origin(*origin, .002, .002)) as ds:
                    ds.write(self.data)
                out = self.run_index({'index': 'NDVI', 'red_band': 1, 'nir_band': 2})
                self.assertTrue(Path(out['_file']).is_file())
                self.assertNotIn('map_bounds', out['raster'])
                self.assertTrue(out['raster']['map_unavailable'])
                with self.assertRaises(GeoError) as error:
                    map_preview(out['_file'], 'NDVI')
                self.assertEqual(error.exception.code, code)


class SpectralWorkbenchTests(unittest.TestCase):
    def test_import_trial_preview_download_and_cross_project_rejection(self):
        from backend.server import Workspace
        from rasterio.io import MemoryFile
        with tempfile.TemporaryDirectory() as folder:
            workspace = Workspace(Path(folder) / 'test.db', node_delay=0)
            p = workspace.platform
            try:
                with MemoryFile() as memory:
                    with memory.open(driver='GTiff', width=2, height=1, count=2, dtype='float32',
                                     crs='EPSG:4326', transform=from_origin(113, 30, .001, .001)) as ds:
                        ds.write(np.array([[[1, 2]], [[3, 2]]], dtype='float32'))
                    raw = memory.read()
                job = p.import_file('local', {'filename': 'synthetic.tif', 'content': base64.b64encode(raw).decode(), 'request_id': uuid.uuid4().hex})
                asset = p.confirm_import('local', job['id'], {'base_revision': 1, 'source': '合成测试', 'period': '不适用', 'license': '测试'})
                scene = p.save_scene('local', {'name': '合成影像NDVI验收', 'nodes': [
                    {'id': 'input', 'atom': 'A01', 'inputs': [], 'params': {'asset_id': asset['id']}},
                    {'id': 'index', 'atom': 'A13', 'inputs': ['input'], 'params': {'index': 'NDVI', 'red_band': 1, 'nir_band': 2}},
                    {'id': 'result', 'atom': 'A12', 'inputs': ['index'], 'params': {}}]})
                self.assertTrue(scene['validation']['valid'], scene['validation']['gaps'])
                task = p.create_task('local', p.scene_snapshot(scene), {'request_id': uuid.uuid4().hex})
                end = time.monotonic() + 5
                while time.monotonic() < end:
                    task = p.get('task', task['id'], 'local')
                    if task['status'] in ('failed', 'succeeded'):
                        break
                    time.sleep(.02)
                self.assertEqual(task['status'], 'succeeded', task.get('error'))
                result = p.get('result', task['result_id'], 'local')
                self.assertAlmostEqual(result['data']['metrics']['mean'], .25)
                original = p.file_output('local', 'results', result['id'], 'original')
                with rasterio.open(original) as ds:
                    np.testing.assert_allclose(ds.read(1), [[.5, 0]])
                self.assertEqual(p.file_output('local', 'results', result['id'], 'preview').read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
                self.assertEqual(p.file_output('local', 'results', result['id'], 'map-preview').read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
                project = p.route('POST', ['projects'], {}, {'name': '另一项目'}, 'local')
                with self.assertRaises(GeoError):
                    p.file_output(project['id'], 'results', result['id'], 'original')
                with self.assertRaises(GeoError):
                    p.file_output(project['id'], 'results', result['id'], 'map-preview')
                with self.assertRaises(GeoError):
                    p.file_output(project['id'], 'assets', asset['id'], 'original')
            finally:
                workspace.close()


if __name__ == '__main__':
    unittest.main()
