"""`get system status`(Managed Switch側)の実行・パース。

FortiSwitchOSの`get system status`は、FortiOS(FortiGate)の同名コマンドと同じ
出力レイアウトを持つ(`Version: <model> v<major>.<minor>.<patch>,build<build>,...`
形式)。実機での確認例(旧実装`msw/cli/get/system_status.py`のdocstringに
残っていたコメント、ユーザーの試験環境での過去の実機出力):

```
Version: FortiSwitch-224E v7.4.3,build0830,240422 (GA)
Serial-Number: S224ENTF00000003
Firmware Signature: valid
Boot: Warmboot
BIOS version: 04000004
System Part-Number: P21932-03
Burn in MAC: 00:00:5e:00:53:01
Hostname: FSW01
Security mode: none
Distribution: International
Branch point: 830
System time: Wed Jul 30 09:02:13 2025
```

そのため正規表現自体は`net_config.ftnt.fgt.cli.get.system_status`と同じ形を
採用している(重複コードだが、FGT側とMSW側で将来レイアウトが分岐した場合に
互いを壊さないよう、あえて独立したモジュールにしてある)。
"""
from __future__ import annotations

import re

VERSION_RE = re.compile(
    r'Version:\s*(?P<model>\S+)\s+v(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+),build(?P<build>\d+)'
)
SERIAL_RE = re.compile(r'Serial-Number:\s*(?P<serial>\S+)')
HOSTNAME_RE = re.compile(r'Hostname:\s*(?P<hostname>\S+)')


class SystemStatus:
    """`cli.get.system_status`名前空間(MSW版)。"""

    def __init__(self, cli):
        self.cli = cli

        self.hostname = ''
        self.serial = ''
        self.model = ''
        self.major = ''
        self.minor = ''
        self.patch = ''
        self.build = ''
        self.version = ''
        self.raw_output = ''

    def get(self, timeout: float = None) -> dict:
        """`get system status`を実行し、結果を自身の属性にパースして格納する。

        戻り値は{'code', 'msg', 'output'}(生の実行結果)。パース結果は
        `self.hostname`等のインスタンス属性から参照する。
        """
        let = self.cli.execute_command_no_page('get system status', timeout=timeout)
        if let['code'] != 0:
            return let

        output = let['output']
        self.raw_output = output
        self._parse(output)

        return let

    def _parse(self, output: str) -> None:
        m = VERSION_RE.search(output)
        if m:
            self.model = m.group('model')
            self.major = m.group('major')
            self.minor = m.group('minor')
            self.patch = m.group('patch')
            self.build = m.group('build')
            self.version = f'{self.major}.{self.minor}.{self.patch}'

        m = SERIAL_RE.search(output)
        if m:
            self.serial = m.group('serial')

        m = HOSTNAME_RE.search(output)
        if m:
            self.hostname = m.group('hostname')
