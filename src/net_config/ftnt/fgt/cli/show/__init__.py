"""`show`カテゴリのコマンド群をまとめる名前空間オブジェクト。

コンフィグ全体の取得(`show` / `show full-configuration`)を担当する。
`more`ページャの回避は`FgtCli.execute_command_no_page()`が付与する
`| grep .*`サフィックスによって行う(コンフィグ変更は一切行わない)。
"""
from __future__ import annotations


class Show:
    def __init__(self, cli):
        self.cli = cli

    def get(self, full: bool = False, cmd_strip: bool = True, timeout: float = None) -> dict:
        """コンフィグ全体を取得する。

        Args:
            full: Trueなら`show full-configuration`(デフォルト値も含めた全量)、
                Falseなら`show`(差分のみ、旧実装のデフォルトを踏襲)。
            cmd_strip: 出力先頭にエコーされたコマンド文字列が残っていた場合に除去する。
            timeout: コマンドタイムアウト(秒)。コンフィグ量が多い機種では長めに設定する。
        """
        cmd = 'show full-configuration' if full else 'show'
        let = self.cli.execute_command_no_page(cmd, timeout=timeout)

        if let['code'] == 0 and cmd_strip:
            let['output'] = _strip_echoed_command(let['output'], cmd)

        return let


def _strip_echoed_command(output: str, cmd: str) -> str:
    """出力先頭に残ったコマンドのエコーを取り除く(scrapliは通常strip_prompt=Trueで
    エコー・プロンプト双方を除去するが、念のため旧実装同様の防御的処理を残す)。
    """
    stripped = output.lstrip('\r\n')
    if stripped.startswith(cmd):
        stripped = stripped[len(cmd):].lstrip('\r\n')
    return stripped
