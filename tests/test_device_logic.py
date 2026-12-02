"""M5 AtomS3R のスケッチ（device/atoms3r_sender）のうち、PC の上で試せる部分の試験。

Spresense の行を読む所（gps_line.h）と、kintone に送る JSON を作る所（kintone_record.h）を、
g++ でコンパイルして動かす（device_logic_check.cpp）。Wi-Fi・kintone への送信・本体の画面は、
実機が要るので、ここでは試せない。g++ が無い PC では、とばす。
"""
import hashlib
import json
import re
import shutil
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKETCH = ROOT / "device" / "atoms3r_sender"
SAMPLE = ROOT / "tests" / "sample_gps_lines.txt"


@unittest.skipUnless(shutil.which("g++"), "g++ が無い")
class DeviceLogicTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.program = str(Path(cls.folder.name) / "device_logic_check.exe")
        subprocess.run(["g++", "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", str(SKETCH),
                        str(ROOT / "tests" / "device_logic_check.cpp"), "-o", cls.program], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def run_lines(self, text):
        out = subprocess.run([self.program], input=text.encode("utf-8"), capture_output=True, check=True)
        return out.stdout.decode("utf-8").replace("\r\n", "\n")

    def parse(self, line):
        """1行を読ませて、{"ok","fix","sat","lat","lon"} を返す。"""
        first = self.run_lines(line + "\n").splitlines()[0]
        return dict(pair.split("=") for pair in first.split()[1:])

    def test_sample_lines(self):
        parsed = [dict(p.split("=") for p in row.split()[1:])
                  for row in self.run_lines(SAMPLE.read_text(encoding="utf-8")).splitlines() if row.startswith("LINE ")]
        sendable = [p for p in parsed if p["ok"] == "1" and p["fix"] == "1"]
        # ダミー: Fixの行は 9 行。うち 1 行は 緯度99（範囲の外）なので、送れるのは 8 行
        self.assertEqual(len(sendable), 8)
        self.assertEqual((sendable[0]["sat"], sendable[0]["lat"], sendable[0]["lon"]), ("6", "36.695300", "137.213600"))
        self.assertEqual(len([p for p in parsed if p["ok"] == "1" and p["fix"] == "0"]), 4)   # Fixなしの行

    def test_good_lines(self):
        self.assertEqual(self.parse("GPS,1,12,-33.856800,151.215300"),
                         {"ok": "1", "fix": "1", "sat": "12", "lat": "-33.856800", "lon": "151.215300"})
        self.assertEqual(self.parse("  GPS,0,3,,\r")["ok"], "1")           # 前後の空白と改行は、あってもよい
        self.assertEqual(self.parse("GPS,1,7,90,180")["ok"], "1")           # 範囲の端

    def test_bad_lines_are_rejected(self):
        for bad in ("# Gnss setup OK", "", "GPS", "GPS,1,7,36.7", "GPS,1,7,36.7,137.2,9", "GPS,2,7,36.7,137.2",
                    "GPS,1,x,36.7,137.2", "GPS,1,7,,", "GPS,1,7,abc,137.2", "GPS,1,7,1e5,137.2", "GPS,1,7,36.7,",
                    "GPS,1,7,90.1,137.2", "GPS,1,7,36.7,-180.5", "GPS,0,3,36.7,137.2", "XGPS,1,7,36.7,137.2",
                    "GPS,1,7,36.7,137.2" + "0" * 200):
            self.assertEqual(self.parse(bad)["ok"], "0", bad)

    def test_json_matches_the_kintone_fields(self):
        out = self.run_lines("")
        body = json.loads([row for row in out.splitlines() if row.startswith("JSON ")][0][5:])
        self.assertEqual(body["app"], "12")
        self.assertEqual({k: v["value"] for k, v in body["record"].items()},
                         {"device_id": "plow-1", "lat": "36.695300", "lon": "137.213600", "num_sat": "7",
                          "measured_at": "2026-12-02T15:10:20+09:00"})
        self.assertIn("REJECT small_buffer=1 bad_device=1 bad_app=1 bad_time=1", out)

    def test_root_certificate_matches_its_fingerprint(self):
        """kintone_root_ca.h の証明書が、説明に書いてある SHA-256 と、同じか（書き写しの誤りが無いか）。"""
        pem = re.search(r"-----BEGIN CERTIFICATE-----.*-----END CERTIFICATE-----", self.run_lines(""), re.S).group(0)
        actual = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
        header = (SKETCH / "kintone_root_ca.h").read_text(encoding="utf-8")
        written = re.search(r"SHA-256 : ([0-9A-F:]+)", header).group(1).replace(":", "")
        self.assertEqual(actual, written)

    def test_secrets_are_placeholders_and_ignored_by_git(self):
        example = (SKETCH / "secrets.example.h").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r'#define \w+ "YOUR_[A-Z_]+', example)), 5)   # 見本は、YOUR_... のまま
        self.assertIn("device/atoms3r_sender/secrets.h", (ROOT / ".gitignore").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
