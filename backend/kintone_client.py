"""kintone REST API で、レコードを読む（閲覧だけ。追加・変更・削除は、しない）。

使うAPI: 複数のレコードを取得する  GET {KINTONE_BASE_URL}/k/v1/records.json
認証   : APIトークン（X-Cybozu-API-Token ヘッダー）。app.py には「レコード閲覧」だけのトークンを渡す。

守っていること:
  - APIトークンは、エラーの文にも、ログにも、出さない。
  - https だけに送る（この PC の中の試験用サーバー 127.0.0.1 だけ、http を許す）。
  - 別の場所へ転送（リダイレクト）されても、ついて行かない（トークンを、よそへ送らないため）。
"""
import json
import urllib.error
import urllib.parse
import urllib.request

PLACEHOLDER = "YOUR_"   # 設定が、見本の値（YOUR_...）のままかどうかの目印


class KintoneError(Exception):
    """kintone から読めなかった（理由は、画面に出してよい文）。"""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None   # ついて行かない → HTTPError になる


_opener = urllib.request.build_opener(_NoRedirect)


def is_configured(base_url, app_id, token):
    """3つの設定が、どれも入っていて、見本の値（YOUR_...）のままでないか。"""
    return all(v and PLACEHOLDER not in str(v) for v in (base_url, app_id, token))


def check_base_url(base_url):
    u = urllib.parse.urlparse(str(base_url))
    if u.scheme == "https" and u.hostname:
        return
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"):
        return
    raise KintoneError("KINTONE_BASE_URL は https://○○.cybozu.com の形で書いてください")


def get_records(base_url, app_id, token, query, fields=(), timeout=15):
    """条件（query）に合うレコードのリストを返す。1回で、最大500件。"""
    check_base_url(base_url)
    params = [("app", str(app_id)), ("query", query)]
    params += [("fields[%d]" % i, f) for i, f in enumerate(fields)]
    url = str(base_url).rstrip("/") + "/k/v1/records.json?" + urllib.parse.urlencode(params)
    # GET では、Content-Type を付けない（kintone の決まり。パラメーターは URL に入れる）
    req = urllib.request.Request(url, headers={"X-Cybozu-API-Token": str(token)})
    try:
        with _opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))["records"]
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
            detail = "%s %s" % (body.get("code", ""), body.get("message", ""))
        except (ValueError, AttributeError):
            detail = ""
        raise KintoneError("kintone がエラーを返しました（HTTP %d）%s" % (e.code, detail.strip())) from None
    except (urllib.error.URLError, OSError) as e:
        raise KintoneError("kintone につながりません（%s）" % getattr(e, "reason", e)) from None
    except (ValueError, KeyError, TypeError):
        raise KintoneError("kintone の返事の形が、想定と違います") from None
