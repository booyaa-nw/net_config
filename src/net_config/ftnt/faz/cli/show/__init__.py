"""`show`カテゴリのコマンド群をまとめる名前空間オブジェクト(FAZ版)。

## `| grep .*`(ページャ回避サフィックス)を付与しない(ユーザー指定)

FGT/MSWの`show`系コマンドは`more`ページャ回避のため`| grep .*`を末尾に自動付与する
(`execute_command_no_page()`)が、FAZの`show`コマンドについては「`| grep .*`は
不要です」とユーザーより明示的に指定があったため、本モジュールでは生コマンドを
そのまま送る`execute_command()`を使う。

付与してはいけない理由は当初未確認だったが、2026-09-23、実機の`get system status`で
`| grep .*`を付けたところ`command parse error before '|'`となることが判明し、FAZの
CLIはそもそもパイプ構文自体を受け付けないと分かった(詳細は`net_config.ftnt.faz.cli`の
モジュールdocstring参照)。`show`側でこの不具合が顕在化しなかったのは、単に
最初から`| grep .*`を付与していなかったため。
"""
from __future__ import annotations


class Show:
    def __init__(self, cli):
        self.cli = cli

    def get(self, full: bool = False, cmd_strip: bool = True, timeout: float = None) -> dict:
        """コンフィグ全体を取得する。

        Args:
            full: Trueなら`show full-configuration`、Falseなら`show`(既定、
                ユーザー指定のコマンド)。
            cmd_strip: 出力先頭にエコーされたコマンド文字列が残っていた場合に除去する。
            timeout: コマンドタイムアウト(秒)。
        """
        cmd = 'show full-configuration' if full else 'show'
        # FGT/MSWと異なり`| grep .*`は付与しない(モジュールdocstring参照)。
        let = self.cli.execute_command(cmd, timeout=timeout)
        if let['code'] == 0 and cmd_strip:
            let['output'] = _strip_echoed_command(let['output'], cmd)
        return let


def _strip_echoed_command(output: str, cmd: str) -> str:
    stripped = output.lstrip('\r\n')
    if stripped.startswith(cmd):
        stripped = stripped[len(cmd):].lstrip('\r\n')
    return stripped
