"""`show configuration`(コンフィグバックアップ)の取得。

ページャは`AxCli.login()`で`set terminal pager disable`済みのため、そのまま
コマンドを送る。完了判定は`AxCli.login()`で装置名限定・行頭アンカー付きに
差し替えたプロンプトパターンで行う(コンフィグ内の行が偶然プロンプトに見える
ことによる誤判定の防止)。

コンフィグ上のホスト名(`hostname "ax3660s-01"`)もここで取り出す
(`AxInfo.hostname`、ファイル名に使う)。
"""
from __future__ import annotations

import re

HOSTNAME_RE = re.compile(r'^hostname\s+"?([^"\r\n]+?)"?\s*$', re.M)

COMMAND = 'show configuration'


class Configuration:
    def __init__(self, cli):
        self.cli = cli
        self.hostname = ''

    def get(self, timeout: float = None) -> dict:
        let = self.cli.execute_command(COMMAND, timeout=timeout)
        if let['code'] != 0:
            return let
        output = strip_echoed_command(let['output'], COMMAND)
        # scrapliは末尾のプロンプト除去時に最終行の改行も落とすため、ファイルとして
        # 自然な形(末尾改行あり)に戻す。
        if output and not output.endswith('\n'):
            output += '\n'
        let['output'] = output
        m = HOSTNAME_RE.search(output)
        self.hostname = m.group(1).strip() if m else ''
        if self.hostname:
            self.cli.ax_info.hostname = self.hostname
        return let


def strip_echoed_command(output: str, cmd: str) -> str:
    """出力先頭にエコーされたコマンド文字列(とプロンプト)が残っていた場合に除去する。"""
    stripped = output.lstrip('\r\n')
    first, sep, rest = stripped.partition('\n')
    if first.rstrip().endswith(cmd):
        return rest.lstrip('\r\n')
    return stripped
