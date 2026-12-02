"""kintone の代わりをする、試験用の小さなサーバー（この PC の中だけで動く。本物の kintone には、つながない）。

本物と同じ形で答える API:
  GET /k/v1/records.json  … レコードを、新しい順に返す（app.py が使う）
APIトークン（X-Cybozu-API-Token）が違うと、本物と同じように、エラーを返す。
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


class FakeKintone:
    def __init__(self, token="test-token"):
        self.token = token
        self.records = []        # 入っているレコード（古い順）
        self.requests = []       # 受け取ったリクエスト: (メソッド, パス, ヘッダー)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.base_url = "http://127.0.0.1:%d" % self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    def add(self, **fields):
        """試験の準備: レコードを1件、入れておく。"""
        self.records.append({k: {"value": str(v)} for k, v in fields.items()})

    def _handler(fake):
        class Handler(BaseHTTPRequestHandler):
            def _reply(self, code, obj):
                data = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _authorized(self):
                fake.requests.append((self.command, self.path, dict(self.headers)))
                if self.headers.get("X-Cybozu-API-Token") == fake.token:
                    return True
                self._reply(520, {"code": "GAIA_IA02", "id": "test", "message": "APIトークンが正しくありません。"})
                return False

            def do_GET(self):
                if not self._authorized():
                    return
                if urlparse(self.path).path != "/k/v1/records.json":
                    return self._reply(404, {"code": "NOT_FOUND", "message": "not found"})
                newest_first = [{**r, "$id": {"value": str(i + 1)}} for i, r in enumerate(fake.records)][::-1]
                self._reply(200, {"records": newest_first[:500], "totalCount": None})

            def log_message(self, *args):
                pass
        return Handler
