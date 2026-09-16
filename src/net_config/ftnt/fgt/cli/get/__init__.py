"""`get`カテゴリのコマンド群をまとめる名前空間オブジェクト。

FortiOS CLIの`get ...`系コマンドに対応する。旧実装の
`cli.get.system_status.get()`という呼び出し体系を踏襲している。
"""
from net_config.ftnt.fgt.cli.get.system_status import SystemStatus
from net_config.ftnt.fgt.cli.get.system_ha_status import SystemHaStatus


class Get:
    def __init__(self, cli):
        self.cli = cli
        self.system_status = SystemStatus(cli)
        self.system_ha_status = SystemHaStatus(cli)
