"""`get`カテゴリのコマンド群をまとめる名前空間オブジェクト(FAZ版)。"""
from net_config.ftnt.faz.cli.get.system_status import SystemStatus


class Get:
    def __init__(self, cli):
        self.cli = cli
        self.system_status = SystemStatus(cli)
