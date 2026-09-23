"""`execute`カテゴリのコマンド群をまとめる名前空間オブジェクト(MSW版)。

現時点では`tac_report`(TAC report取得。内部で実行するコマンドは実際には
`diagnose debug report`、2026-09-22に実機で判明し修正済み。
`execute/tac_report.py`のモジュールdocstring参照)のみ実装。
"""
from net_config.ftnt.msw.cli.execute.tac_report import TacReport


class Execute:
    def __init__(self, cli):
        self.cli = cli
        self.tac_report = TacReport(cli)
