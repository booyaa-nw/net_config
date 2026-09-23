"""`get system status`(FortiAnalyzer側)の実行・パース。

## 実機出力レイアウト(2026-09-23、ユーザー提供の実機出力で確定)

当初、FortiGate/FortiSwitchと同じ`"Version: <model> v<major>.<minor>.<patch>,build<build>,..."`
という出力レイアウト(FortiOSファミリー共通の書式)を前提に実装していたが、これは
実機未確認のままFGT側からのコピーで書いた**誤った仮定**だった。2026-09-23、
ユーザーに実機(`FAZ_VM`)で`get system status`(パイプ無し)を実行いただいたところ、
実際には以下の、項目名を固定幅に揃えた`<項目名(パディング)>: <値>`という
レイアウトであることが判明した(FGT/MSWとは明確にレイアウトが異なる):

```
FAZ_VM # get system status
Platform Type                   : FAZVM64-HV
Platform Full Name              : FortiAnalyzer-VM64-HV
Version                         : v7.4.11-build2804 260506 (GA.M)
Serial Number                   : FAZ-VMTM00000001
BIOS version                    : 04000002
Hostname                        : FAZ_VM
Max Number of Admin Domains     : 2
Admin Domain Configuration      : Enabled
FIPS Mode                       : Disabled
HA Mode                         : Standalone
Branch Point                    : 2804
Release Version Information     : GA.M
Current Time                    : Tue Sep 22 10:13:33 PDT 2026
Daylight Time Saving            : Yes
Time Zone                       : (GMT-8:00) Pacific Time (US & Canada).
x86-64 Applications             : Yes
Disk Usage                      : Free 117.55GB, Total 124.44GB
File System                     : Ext4
License Status                  : Valid
Image Signature                 : Image is GA Certified
```

旧レイアウト前提の正規表現(`Hostname:`の直後にコロン、項目名とコロンの間に
空白を許容しない書式)では、
項目名とコロンの間にパディング用の空白が挟まるこの実機出力に一切マッチせず、
`hostname`(他`serial`/`version`等も同様)が常に空文字列のままになっていた。
これが「バックアップファイル名が`unknown_<timestamp>.conf`になる」
「システムバックアップのファイル名がホスト名ではなくアドレス基準になる」
「TAC reportが正しく取得できない(`execute.tac_report.get()`に渡す
`expected_hostname`が空文字列になり、完了判定用プロンプトパターンが
`^\\s*(?:\\(...\\))?\\s*#\\s*$`という、ほぼ任意の"#"で終わる行にマッチして
しまうほど緩くなるため)」という、一見バラバラに見えた3件の不具合の
共通の根本原因だった。

下記の正規表現は、項目名とコロンの間の空白量を任意長で許容する形に修正し、
実機出力で確認済みの項目名(`Platform Full Name`/`Version`/`Serial Number`/
`Hostname`)に合わせてある。`model`は`Platform Full Name`から取る(旧実装は
`Version`行の先頭トークンから取っていたが、新レイアウトの`Version`行には
モデル名が含まれないため)。`Version`の書式も`v<major>.<minor>.<patch>-build<build>`
(カンマ区切りではなくハイフン区切り)に変わっている。

正規表現自体は`net_config.ftnt.fgt.cli.get.system_status`/
`net_config.ftnt.msw.cli.get.system_status`とは別モジュールとして独立させて
あるので、FGT/MSW側のパターンには影響しない。

## `| grep .*`を付与しない(2026-09-23、実機で発見した不具合の修正)

FGT/MSWの同名モジュールは`cli.execute_command_no_page()`(`| grep .*`付与)を
使うが、本モジュールは`cli.execute_command()`(パイプ無し)を使う。実機で
`get system status | grep .*`を実行したところ`command parse error before '|'`が
返り、FAZのCLIはそもそもパイプ構文を受け付けないことが判明した(詳細は
`net_config.ftnt.faz.cli`のモジュールdocstring参照)。
"""
from __future__ import annotations

import re

MODEL_RE = re.compile(r'Platform Full Name\s*:\s*(?P<model>\S+)')
VERSION_RE = re.compile(
    r'Version\s*:\s*v(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)-build(?P<build>\d+)'
)
SERIAL_RE = re.compile(r'Serial Number\s*:\s*(?P<serial>\S+)')
HOSTNAME_RE = re.compile(r'Hostname\s*:\s*(?P<hostname>\S+)')


class SystemStatus:
    """`cli.get.system_status`名前空間(FAZ版)。"""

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
        # `| grep .*`は付与しない(モジュールdocstring「`| grep .*`を付与しない」参照)。
        let = self.cli.execute_command('get system status', timeout=timeout)
        if let['code'] != 0:
            return let
        output = let['output']
        self.raw_output = output
        self._parse(output)
        return let

    def _parse(self, output: str) -> None:
        m = MODEL_RE.search(output)
        if m:
            self.model = m.group('model')
        m = VERSION_RE.search(output)
        if m:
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
