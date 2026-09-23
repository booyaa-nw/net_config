"""`show`カテゴリのコマンド群をまとめる名前空間オブジェクト(MSW版)。

FortiSwitchOSも`show`/`show full-configuration`でコンフィグを取得でき、
moreページャの回避は(FGT側と同じく)`| grep .*`サフィックス付与で行う
(旧実装`msw/cli/show/__init__.py`踏襲、実機での`show`系コマンド自体の
最終確認は2026-09-22時点ではまだ)。
"""
from __future__ import annotations


class Show:
    def __init__(self, cli):
        self.cli = cli

    def get(self, full: bool = False, cmd_strip: bool = True, timeout: float = None) -> dict:
        """コンフィグ全体を取得する。

        Args:
            full: Trueなら`show full-configuration`、Falseなら`show`(差分のみ)。
            cmd_strip: 出力先頭にエコーされたコマンド文字列が残っていた場合に除去する。
            timeout: コマンドタイムアウト(秒)。
        """
        cmd = 'show full-configuration' if full else 'show'
        let = self.cli.execute_command_no_page(cmd, timeout=timeout)

        if let['code'] == 0 and cmd_strip:
            let['output'] = _strip_echoed_command(let['output'], cmd)

        return let


def _strip_echoed_command(output: str, cmd: str) -> str:
    stripped = output.lstrip('\r\n')
    if stripped.startswith(cmd):
        stripped = stripped[len(cmd):].lstrip('\r\n')
    return stripped
