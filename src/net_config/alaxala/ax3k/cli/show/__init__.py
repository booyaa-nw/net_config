"""`show`カテゴリのコマンド群をまとめる名前空間オブジェクト(Alaxala AX3000版)。"""
from net_config.alaxala.ax3k.cli.show.configuration import Configuration
from net_config.alaxala.ax3k.cli.show.tech_support import TechSupport
from net_config.alaxala.ax3k.cli.show.version import Version


class Show:
    def __init__(self, cli):
        self.cli = cli
        self.version = Version(cli)
        self.configuration = Configuration(cli)
        self.tech_support = TechSupport(cli)
