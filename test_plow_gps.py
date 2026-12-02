"""plow_gps.ps1 の確認（ダミーのファイルを読ませて、server.Handler に送る）。ブラウザは開かない。

実行（実装フォルダで）: python test_plow_gps.py
PowerShell のスクリプト実行が、PCの設定で止められている場合は、その旨を表示して終わる
（設定は、このテストでは、変えない）。
"""
import json
import os
import subprocess
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import server  # noqa: E402


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/api/v1/plow-position" % port

    # -ExecutionPolicy Bypass: この1回の実行だけ、スクリプトの実行を許す（PC全体の設定は、変えない）。
    # 中身を読んだ plow_gps.ps1 だけに使う。
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "plow_gps.ps1"),
           "-InputFile", os.path.join(HERE, "plow_gps_sample.txt"), "-Url", url]
    r = subprocess.run(cmd, capture_output=True, timeout=60)
    out = r.stdout.decode("cp932", errors="replace")
    err = r.stderr.decode("cp932", errors="replace")
    print("returncode:", r.returncode)
    print("--- stdout ---")
    print(out)
    if err.strip():
        print("--- stderr ---")
        print(err[:1500])
    if r.returncode != 0:
        print("PowerShell のスクリプトが、実行できませんでした（上の表示を確認）")
        srv.shutdown()
        sys.exit(1)

    with urllib.request.urlopen(url, timeout=5) as resp:
        d = json.loads(resp.read().decode("utf-8"))
    v = d.get("vehicles", [])
    print("vehicles:", len(v))
    for x in v:
        # 位置の数字は、表示しない
        print({k: x[k] for k in x if k not in ("lat", "lon", "trail")}, "trail_len =", len(x.get("trail", [])))
    srv.shutdown()

    ok = (len(v) == 1 and v[0].get("source") == "gps" and v[0].get("id") == "spresense")
    # ダミー: Fixの行は 9 行。うち 1 行は 緯度99（範囲外）なので、読み飛ばし → 送信は 8 回
    ok = ok and len(v[0].get("trail", [])) == 8
    print("OK" if ok else "NG")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
