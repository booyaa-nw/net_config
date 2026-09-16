"""`get system ha status`の実行・パース。

旧実装(`fg/cli/__init__.py`の`get_ha_node_info()`)の正規表現をベースにしているが、
実機検証で判明した不具合を修正している(詳細はREADME/設計メモの
「実機検証中に判明した問題と対応」を参照)。

## 2026-09-16修正: "Master:"/"Slave :"プレフィックスの混入バグ

旧実装の正規表現`(\\S+)\\s*,\\s*(\\w+),\\s*HA cluster index\\s*=\\s*(\\d+)`は、
FortiOSの実際の出力(例: `Master:FGT-Primary , FGT..., HA cluster index = 0`)で
"Master:"/"Slave :"というプレフィックスがホスト名と空白無しで連続しているため、
`(\\S+)`がプレフィックスごとホスト名を飲み込んでしまい、`primary_hostname`が
"Master:FGT-Primary"のようになってしまっていた。

これにより`get(own_hostname=...)`の「自ホスト名と一致する方をprimaryとみなす」
判定が常に不一致になり、PrimaryとSecondaryの`cluster_index`が入れ替わって
格納される実害があった(実機で`login_secondary()`が
"timed out sending interactive input to device"で失敗する原因として発覚)。
`execute ha manage <cluster_index> ...`が自分自身のindexを指してしまい、
FortiGateがパスワードプロンプトを出さないため待受がタイムアウトしていた。

`(?:Master|Slave|Primary|Secondary)\\s*:\\s*`をプレフィックスとして明示的に
読み飛ばす形に修正した。プレフィックス自体は(FortiOSのバージョン/表示設定に
よっては付かない可能性もゼロではないため)省略可能とし、プレフィックスが無い
出力でも従来通りパースできるようにしている。
"""
from __future__ import annotations

import re

CLUSTER_MEMBER_RE = re.compile(
    r'(?:(?:Master|Slave|Primary|Secondary)\s*:\s*)?'
    r'(\S+)\s*,\s*(\w+),\s*HA cluster index\s*=\s*(\d+)'
)


class SystemHaStatus:
    """`cli.get.system_ha_status`名前空間。"""

    def __init__(self, cli):
        self.cli = cli

        self.exist_secondary = False
        self.primary_hostname = ''
        self.primary_serial = ''
        self.primary_cluster_index = ''
        self.secondary_hostname = ''
        self.secondary_serial = ''
        self.secondary_cluster_index = ''
        self.raw_output = ''

    def get(self, own_hostname: str = '', timeout: float = None) -> dict:
        """`get system ha status`を実行し、Primary/Secondaryの情報をパースする。

        Args:
            own_hostname: 自身(ログイン中のノード)のホスト名。どちらが
                Primary/Secondaryかを判定するために使う(旧実装踏襲)。
        """
        let = self.cli.execute_command_no_page('get system ha status', timeout=timeout)
        if let['code'] != 0:
            return let

        output = let['output']
        self.raw_output = output

        matches = CLUSTER_MEMBER_RE.findall(output)
        self.exist_secondary = len(matches) >= 2

        if not matches:
            let['code'] = 1
            let['msg'] = '[Error] Failed to parse HA cluster members from "get system ha status" output'
            return let

        # 自ホスト名と一致する方をprimary(=自分自身)とみなす(旧実装踏襲)
        if own_hostname and matches[0][0] != own_hostname and len(matches) >= 2:
            primary, secondary = matches[1], matches[0]
        else:
            primary = matches[0]
            secondary = matches[1] if len(matches) >= 2 else None

        self.primary_hostname, self.primary_serial, self.primary_cluster_index = primary
        if secondary:
            self.secondary_hostname, self.secondary_serial, self.secondary_cluster_index = secondary

        return let
