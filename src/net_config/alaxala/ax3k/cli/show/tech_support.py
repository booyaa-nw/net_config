"""`show tech-support`(TAC report相当)の取得。

## 装置管理者モードのパスワード再入力(ユーザー指定)

enableパスワードが設定されている装置では、装置管理者モード(`#`)で実行しても
改めてパスワードの入力を求められる:

```
ax3660s-01# show tech-support
Specify Password for Administrator Mode.:
```

パスワードを誤ると、以下のように再入力するか(y/n)を繰り返し聞かれる。
**3回失敗したら`n`を送って終了する**(ユーザー指定)。

```
Password for Administrator Mode Invalid.
Is the Password retyped?(y/n)
```

enableパスワードが設定されていない装置では入力を求められず、そのまま出力が
始まる想定(どちらになるかは装置の応答で判断する)。

## 完了判定

実機サンプル(AX3660S、約3.3MB・生成に約4分)の出力には、`###START###`のように
`#`で終わる行や、`KEY ... nwadmin(ttyp0):ax3660s-01# show tech-support`のように
プロンプト文字列を行の途中に含む行が多数含まれる。完了判定には、装置名限定・
行頭アンカー付き・`#`のみ(装置管理者モードで実行しているため)のパターンを使い、
これらに誤反応しないようにしている(`AxCli`のモジュールdocstring参照)。

FortiOSの`execute tac report`と同様、レポート内には個々の診断コマンドの
エラー文言が正常な内容として含まれ得るため、エラーキーワード検出は行わない。
"""
from __future__ import annotations

import re
from typing import Optional

DEFAULT_TIMEOUT = 900.0
MAX_PASSWORD_ATTEMPTS = 3

COMMAND = 'show tech-support'

PASSWORD_PROMPT = r"Specify Password for Administrator Mode\.:\s*"
RETYPE_PROMPT = r"Is the Password retyped\?\s*\(y/n\)\s*"

_PASSWORD_PROMPT_RE = re.compile(rf'^{PASSWORD_PROMPT}$', re.I)
_RETYPE_PROMPT_RE = re.compile(rf'^{RETYPE_PROMPT}$', re.I)


class TechSupport:
    def __init__(self, cli):
        self.cli = cli

    def get(self, timeout: Optional[float] = None) -> dict:
        # 循環importを避けるため関数内でimportする
        from net_config.alaxala.ax3k.cli import interact_pattern, prompt_body, strict_prompt_pattern

        cli = self.cli
        if cli.conn is None:
            return {'code': 1, 'msg': '[Error] Not logged in', 'output': ''}

        timeout = timeout or DEFAULT_TIMEOUT
        name = cli.ax_info.prompt_name
        done_body = prompt_body(name, '#')
        pattern = interact_pattern(PASSWORD_PROMPT, RETYPE_PROMPT, done_body)
        done_re = re.compile(rf'^{done_body}$', re.I)

        let = cli.send_interactive([(COMMAND, pattern, False)], timeout=timeout)
        failures = 0
        # 無限ループ防止(パスワード入力+再入力確認の往復が想定回数を超えたら打ち切る)
        for _ in range(MAX_PASSWORD_ATTEMPTS * 2 + 2):
            if let['code'] != 0:
                return let
            tail = _last_line(let['output']).strip()

            if done_re.match(tail):
                return {'code': 0, 'msg': '', 'output': _clean_report(let['output'])}

            if _PASSWORD_PROMPT_RE.match(tail):
                let = cli.send_interactive([(cli.enable_password, pattern, True)], timeout=timeout)
                continue

            if _RETYPE_PROMPT_RE.match(tail):
                failures += 1
                if failures >= MAX_PASSWORD_ATTEMPTS:
                    end = cli.send_interactive(
                        [('n', strict_prompt_pattern(name, '#'), True)], timeout=cli.timeout)
                    msg = (f'[Error] {COMMAND}: password for Administrator Mode invalid '
                           f'({failures} times), aborted')
                    if end['code'] != 0:
                        msg += f' / {end["msg"]}'
                    return {'code': 1, 'msg': msg, 'output': ''}
                let = cli.send_interactive([('y', pattern, True)], timeout=cli.timeout)
                continue

            return {'code': 1, 'msg': f'[Error] {COMMAND}: unexpected response {tail!r}', 'output': ''}

        return {'code': 1, 'msg': f'[Error] {COMMAND}: too many interactions', 'output': ''}


def _last_line(output: str) -> str:
    for line in reversed(output.replace('\r', '').split('\n')):
        if line.strip():
            return line
    return ''


def _clean_report(output: str) -> str:
    """先頭のコマンドエコー・パスワードプロンプトと、末尾のプロンプト行を除去する。"""
    lines = output.replace('\r', '').split('\n')
    # 末尾のプロンプト行(と空行)を除去
    while lines and not lines[-1].strip():
        lines.pop()
    if lines:
        lines.pop()
    # 先頭の空行・コマンドエコー・パスワードプロンプトを除去
    while lines and (not lines[0].strip() or lines[0].rstrip().endswith(COMMAND)
                     or _PASSWORD_PROMPT_RE.match(lines[0].strip())):
        lines.pop(0)
    return '\n'.join(lines) + '\n'
