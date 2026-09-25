"""`backup`カテゴリのコマンド群をまとめる名前空間オブジェクト(Alaxala AX3000版)。"""
from net_config.alaxala.ax3k.cli.backup.ftp import BackupFtp


class Backup:
    def __init__(self, cli):
        self.cli = cli
        self.ftp = BackupFtp(cli)
