"""`execute switch-controller get-conn-status`(FortiLink管理スイッチの接続状態一覧)の
実行・パース。

MSW(FortiLink管理スイッチ)バックアップ/TAC report取得機能(2026-09-22、ユーザー依頼)の
一環として実装。

## 実機出力サンプル(2026-09-22、FortiGate-60F v7.6.7、実機`172.31.100.207`にて採取・
ユーザーより提供いただいたv7.6の接続時/未接続時の実機出力で確認済み)

未接続(Authorized/Down)時:

```
Managed-devices in current vdom root:

FortiLink interface : fortilink
SWITCH-ID                             VERSION           STATUS         FLAG   ADDRESS              JOIN-TIME            SERIAL
S224EPTF00000001                      N/A               Authorized/Down 2                    N/A                         S224EPTF00000001
S224EPTF00000002                      N/A               Authorized/Down 2                    N/A                         S224EPTF00000002

	 Flags: C=config sync, U=upgrading, S=staged, D=delayed reboot pending, E=config sync error, 2=L2, 3=L3, V=VXLAN, T=tunnel, X=External
	 Managed-Switches: 2 (UP: 0 DOWN: 2 MAX: 24)
```

接続(Authorized/Up)時:

```
Managed-devices in current vdom root:

FortiLink interface : fortilink
SWITCH-ID                             VERSION           STATUS         FLAG   ADDRESS              JOIN-TIME            SERIAL
S224EPTF00000001                      v8.0.0 (047)      Authorized/Up   2C   10.255.1.1      Tue Sep 22 17:02:27 2026    S224EPTF00000001
S224EPTF00000002                      v8.0.0 (047)      Authorized/Up   2C   10.255.1.2      Tue Sep 22 17:02:31 2026    S224EPTF00000002

	 Flags: C=config sync, U=upgrading, S=staged, D=delayed reboot pending, E=config sync error, 2=L2, 3=L3, V=VXLAN, T=tunnel, X=External
	 Managed-Switches: 2 (UP: 2 DOWN: 0 MAX: 24)
```

## 列の意味・マッピング(ユーザー指定、2026-09-22)

ヘッダ行の列は左から: `SWITCH-ID` / `VERSION` / `STATUS`(`認証状態/接続状態`、スラッシュ区切り) /
`FLAG` / `ADDRESS`(connecting_from) / `JOIN-TIME` / `SERIAL`。**ユーザーの指定により、
`SWITCH-ID`列を`hostname`として、`SERIAL`列を`serial`として扱う**(今回の実機では両者は
同値だったが、意味としては別物: `SWITCH-ID`はFortiSwitch側で設定されているホスト名相当、
`SERIAL`はハードウェアのシリアル番号)。`VERSION`は未接続時`N/A`(1トークン)、接続時
`vX.Y.Z (build)`という**空白を含む2トークン**になる(旧`get-sync-status`向けコメントに
あった`vX.Y.Z (build)`形式が、実は`get-conn-status`でも接続時には使われることが今回判明。
未接続時のみ`N/A`に変わる、という仕様と判断)。`ADDRESS`も未接続時は`N/A`。`FLAG`は
未接続時`2`、接続時`2C`のように複数文字になることがある。`JOIN-TIME`は未接続時は
値自体が無く(トークンが丸ごと消える)、接続時は空白を含む日時形式(`Tue Sep 22
17:02:27 2026`)になる。

## 経緯(2026-09-22、2回にわたる思い込みミスの記録)

初回実装は、旧チャットに`get-sync-status`向けのコメントとして残っていた実機サンプル
(列構成・`vX.Y.Z (build)`形式)を`get-conn-status`にも同一のものとして(モジュール
docstring内で「未確認」と明記した上で)踏襲していたが、実機の**未接続時**の出力
(`VERSION`が`N/A`、`ADDRESS`も`N/A`、末尾列はホスト名ではなく`SERIAL`)を最初に
確認した際、`VERSION`を単一トークン(`N/A`のみ)と誤って判断し、`vX.Y.Z (build)`形式の
可能性(空白を含む2トークン)を考慮していなかった。その後ユーザーより**接続時**の
実機出力(`v8.0.0 (047)`という空白を含む2トークンのVERSION)を提供いただき、この
思い込みが判明した(未接続時に1回目の修正・実機再確認をお願いした際、すでに
Authorized/Upなスイッチが存在していたため、1回目の修正でも実際には0台検出のまま
だった)。あわせて、`SWITCH-ID`/`SERIAL`列をどちらも「シリアル番号」として扱っていた
(`hostname`は常に空文字のまま、実際のホスト名は個々のMSWへログイン後に別途取得する
設計としていた)点も、ユーザーより「`SWITCH-ID`をホスト名、`SERIAL`をシリアルとして
ください」との明確な指定を受け、今回のパース修正とあわせて是正した。

## `| grep .*`を付与しない理由(2026-09-22、実機で判明・修正)

初回実装では「`execute`系だが出力が長いので`| grep .*`を付与して問題ないはず」と
推測して`execute_command_no_page()`(ページャ回避サフィックス付与)を使っていたが、
これは誤りだった。実機(172.31.100.207)で試したところ、`execute switch-controller
get-conn-status | grep .*`は`(?i)command fail`にマッチする出力を返し、失敗扱いに
なった。ユーザーの指摘により、`| grep .*`を付与するのは`get`/`show`系コマンドのみ
という既存の方針(`architecture/config-backup-design.md`「5. `more`ページャ回避方式」)
に沿っていなかったことが判明: `execute`系コマンドはパイプに対応しないという点で、
既に対応済みの`execute tac report`(`execute.tac_report`)と同じ扱いにすべきだった。
`execute_command_no_page()`ではなく、生コマンドをそのまま送る`execute_command()`に
修正した。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# 認証状態/接続状態がこの組み合わせのものだけをバックアップ/TAC report取得の対象とする
# (ユーザー指定: "Authorized / UP となっているものはバックアップ、TAC取得、それ以外は、
# CLIのメッセージにステータスのみ表示"。旧`readme_msw_backup.md`にも
# 「Authorize/Upのみ対象」と明記されている)。大文字小文字は問わない。
ELIGIBLE_AUTH_STATE = 'authorized'
ELIGIBLE_STATUS = 'up'

# 実機出力(2026-09-22確認、未接続/接続の両方)の1データ行、例:
#   S224EPTF00000001  N/A           Authorized/Down 2    N/A                       S224EPTF00000001
#   S224EPTF00000001  v8.0.0 (047)  Authorized/Up   2C   10.255.1.1  Tue Sep 22 17:02:27 2026  S224EPTF00000001
# 列: SWITCH-ID(→hostname) / VERSION("N/A"または"vX.Y.Z (build)"の空白を含む形式) /
#     STATUS(auth_state/status) / FLAG / ADDRESS / JOIN-TIME(空のことがある) / SERIAL(→serial)
CONN_STATUS_LINE_RE = re.compile(r"""
    ^(?P<hostname>\S+)\s+                                   # SWITCH-ID(ユーザー指定によりホスト名として扱う)
    (?P<version>\S+(?:\s+\(\S*\))?)\s+                       # VERSION("N/A"、または"vX.Y.Z"+"(build)"の2トークン)
    (?P<auth_state>\w+)/(?P<status>\w+)\s+                   # STATUS("認証状態/接続状態")
    (?P<flag>\S+)\s+                                         # FLAG(未接続時"2"、接続時"2C"等)
    (?P<addr>\S+)\s+                                         # ADDRESS("N/A"のこともある)
    (?:(?P<join_time>.+?)\s+)?                                # JOIN-TIME(未接続時はトークンごと無くなる。日時形式は空白を含む)
    (?P<serial>\S+)\s*$                                       # SERIAL(ユーザー指定によりシリアルとして扱う)
""", re.VERBOSE)


@dataclass
class MswConnStatus:
    """1台のManaged Switch分の`execute switch-controller get-conn-status`パース結果。

    `hostname`は`SWITCH-ID`列、`serial`は`SERIAL`列から取得する(ユーザー指定、
    2026-09-22)。今回の実機では両者は同値だったが、意味としては別物として扱う。
    """
    hostname: str = ''
    serial: str = ''
    version: str = ''
    auth_state: str = ''
    status: str = ''
    flag: str = ''
    addr: str = ''
    join_time: str = ''

    @property
    def eligible(self) -> bool:
        """バックアップ/TAC report取得の対象かどうか(Authorized/Up のみ対象)。"""
        return (
            self.auth_state.strip().lower() == ELIGIBLE_AUTH_STATE
            and self.status.strip().lower() == ELIGIBLE_STATUS
        )

    @property
    def display_status(self) -> str:
        """CLI表示用の"Authorized/Up"形式の文字列。"""
        return f'{self.auth_state}/{self.status}'


class SwitchControllerConnStatus:
    """`cli.execute.switch_controller_conn_status`名前空間。"""

    def __init__(self, cli):
        self.cli = cli

        self.msw_list: list[MswConnStatus] = []
        self.raw_output = ''

    def get(self, timeout: float = None) -> dict:
        """`execute switch-controller get-conn-status`を実行し、パースする。

        `execute`系コマンドはパイプに対応しないため、`get`/`show`系のような
        moreページャ回避の`| grep .*`は付与しない(`execute_command_no_page()`
        ではなく`execute_command()`を使う。`execute tac report`と同じ扱い。
        2026-09-22、実機で`| grep .*`付与時に'command fail'誤検出が発生した
        ことから判明・修正)。

        戻り値は{'code', 'msg', 'output'}(生の実行結果)。パース結果は
        `self.msw_list`(`MswConnStatus`のリスト)から参照する。パースできなかった
        行は無視する(コマンド自体の成功/失敗とは無関係に扱う)。
        """
        let = self.cli.execute_command('execute switch-controller get-conn-status', timeout=timeout)
        if let['code'] != 0:
            return let

        output = let['output']
        self.raw_output = output
        self._parse(output)

        return let

    def _parse(self, output: str) -> None:
        self.msw_list = []
        for line in output.splitlines():
            m = CONN_STATUS_LINE_RE.match(line.strip())
            if not m:
                continue
            self.msw_list.append(MswConnStatus(
                hostname=m.group('hostname'),
                serial=m.group('serial'),
                version=m.group('version'),
                auth_state=m.group('auth_state'),
                status=m.group('status'),
                flag=m.group('flag'),
                addr=m.group('addr'),
                join_time=(m.group('join_time') or '').strip(),
            ))
