"""`execute`カテゴリのコマンド群をまとめる名前空間オブジェクト(FAZ版)。

`backup_all_settings`(システムバックアップ、`execute backup all-settings ftp ...`)と
`tac_report`(`execute tac report`、ユーザーの指示により`net_config.ftnt.fgt`側の
実装を再利用するDRY構成)を提供する。
"""
from net_config.ftnt.faz.cli.execute.backup_all_settings import BackupAllSettings
from net_config.ftnt.faz.cli.execute.tac_report import TacReport


class Execute:
    def __init__(self, cli):
        self.cli = cli
        self.backup_all_settings = BackupAllSettings(cli)
        self.tac_report = TacReport(cli)
