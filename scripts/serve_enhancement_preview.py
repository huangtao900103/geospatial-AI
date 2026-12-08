#!/usr/bin/env python3
"""Isolated enhancement preview. Existing 8016 reference maps remain read-only inputs.

New datasets, plans, executions and templates use the independent --db path.
Only the listed reference GET endpoints are forwarded; writes and bundle creation
never reach the original workspace. No integration credentials are copied.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.server import Workspace, LocalServer, make_handler

def reference_get(path):
    parsed=urlsplit(path);p=parsed.path
    if p=='/api/map/config':return True
    if re.fullmatch(r'/api/tianditu/tiles/[a-z_]+/\d+/\d+/\d+',p):return True
    if re.fullmatch(r'/api/tiles/[a-zA-Z0-9_-]+/\d+/\d+/\d+',p):return True
    if p in ['/api/map/layers/rivers','/api/map/layers/weather']:return True
    if p=='/api/agriculture-atlas':return True
    if re.fullmatch(r'/api/agriculture-atlas/[a-zA-Z0-9_-]+',p):return True
    if re.fullmatch(r'/api/agriculture-atlas/[a-zA-Z0-9_-]+/files/[a-zA-Z0-9_.-]+',p):return True
    if p=='/api/map/inspect' and parse_qs(parsed.query).get('kind')==['agriculture_atlas']:return True
    return False

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8017)
    parser.add_argument('--db',type=Path,default=ROOT/'data'/'enhancement-preview.sqlite3')
    args=parser.parse_args()
    workspace=Workspace(args.db)
    Base=make_handler(workspace,static_dir=ROOT/'dist')
    class PreviewHandler(Base):
        def do_GET(self):
            if urlsplit(self.path).path in ('/', '/index.html'):
                content=(ROOT/'dist'/'index.html').read_text().replace('</head>','<meta name="geoai-preview" content="isolated"></head>').encode()
                self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(content)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(content)
                return
            if re.fullmatch(r'/api/agriculture-atlas/[a-zA-Z0-9_-]+/bundle.zip',urlsplit(self.path).path):
                content='本改版中的原平台成果仅供展示。请回到 http://127.0.0.1:8016 下载原成果包；本改版新分析的成果可直接下载。'.encode()
                self.send_response(409);self.send_header('Content-Type','text/plain; charset=utf-8');self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
                return
            if self.path=='/api/enhancement-preview':
                return self.json_response({'isolated':True,'reference_origin':'http://127.0.0.1:8016','message':'验证副本：新数据与任务独立保存；原平台成果仅用于展示。'})
            if reference_get(self.path):
                try:
                    request=Request('http://127.0.0.1:8016'+self.path,headers={'Accept':self.headers.get('Accept','*/*')})
                    with urlopen(request,timeout=20) as response:
                        content=response.read(64*1024*1024+1)
                        if len(content)>64*1024*1024:raise ValueError('参考文件超过预览大小限制，请在原平台下载')
                        self.send_response(response.status)
                        self.send_header('Content-Type',response.headers.get('Content-Type','application/octet-stream'))
                        self.send_header('Content-Length',str(len(content)))
                        self.send_header('Cache-Control','no-store')
                        self.end_headers();self.wfile.write(content)
                except HTTPError as error:
                    data=error.read(65536);self.send_response(error.code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                except (URLError,ValueError,TimeoutError):
                    data=json.dumps({'error':{'message':'原平台参考服务暂不可用；本副本的导入和分析仍独立可用。'}},ensure_ascii=False).encode()
                    self.send_response(502);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                return
            return super().do_GET()
    server=LocalServer(('127.0.0.1',args.port),PreviewHandler)
    server.quiet=True
    print(f'Enhanced isolated workspace http://127.0.0.1:{args.port}/#/map/map',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close();workspace.close()

if __name__=='__main__':main()
