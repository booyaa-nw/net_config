"""`get`カテゴリのコマンド群をまとめる名前空間オブジェクト(MSW版)。

現時点ではバックアップ/TAC report取得に必要な`system_status`のみ実装。
旧実装にあった`system_interface`/`switch_physical_port`は今回のバックアップ
用途では未使用のため移植していない(必要になった時点で追加する)。
"""
from net_config.ftnt.msw.cli.get.system_status import SystemStatus


class Get:
    def __init__(self, cli):
        self.cli = cli
        self.system_status = SystemStatus(cli)
