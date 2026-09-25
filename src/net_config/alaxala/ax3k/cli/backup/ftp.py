"""`backup ftp <FTPサーバアドレス> <ファイル名> [no-software]`(システムバックアップ)の実行。

## コマンド書式(ユーザー指定)

- 通常: `backup ftp <ftpサーバアドレス> <ファイル名>`
- OS除外: `backup ftp <ftpサーバアドレス> <ファイル名> no-software`

**ポート番号は指定できない**(ユーザー確認)。FortiAnalyzerの
`execute backup all-settings`(`<addr>:<port>`形式で指定可能)と異なるため、
受信側FTPサーバは必ず21番でlistenしている必要がある(`config_backup.alaxala`参照)。

## 対話の流れ(ユーザー提供の実機サンプル)

```
ax3660s-01# backup ftp 172.31.100.173 ax3660s-01_systembakup.dat
Backup information to ax3660s-01_systembakup.dat in FTP(172.31.100.173) .
Input username: nwadmin
Input password:
ftp transfer start.

Executing.
...
Operation normal end.
ftp transfer succeeded.
Backup information success!
ax3660s-01#
```

失敗例: FTPログイン失敗(`Login failed.` / `ftp transfer failed.`)、
FTPサーバ到達不可(`172.31.100.172: Unknown host` / `ftp transfer failed.`)。

成否は`Backup information success!`の有無で判定する(失敗時はこの行が出ず、
`ftp transfer failed.`等でプロンプトに戻る)。
"""
from __future__ import annotations

import re
from typing import Optional

DEFAULT_TIMEOUT = 1800.0

USERNAME_PROMPT = r"Input username:\s*"
PASSWORD_PROMPT = r"Input password:\s*"

_USERNAME_RE = re.compile(rf'^{USERNAME_PROMPT}$', re.I)
_PASSWORD_RE = re.compile(rf'^{PASSWORD_PROMPT}$', re.I)
_SUCCESS_RE = re.compile(r'Backup information success', re.I)
_FAILURE_LINE_RE = re.compile(r'(fail|unknown host|error|refused|timed? ?out)', re.I)


def build_command(ftp_addr: str, filename: str, no_software: bool = False) -> str:
    cmd = f'backup ftp {ftp_addr} {filename}'
    if no_software:
        cmd += ' no-software'
    return cmd


class BackupFtp:
    def __init__(self, cli):
        self.cli = cli

    def run(self, ftp_addr: str, filename: str, ftp_user: str, ftp_password: str,
            no_software: bool = False, timeout: Optional[float] = None) -> dict:
        """`backup ftp ...`を実行し、完了(成功/失敗)まで待つ。

        Returns:
            {'code', 'msg', 'output'}。`code == 0`は`Backup information success!`を
            確認できたことを意味する。
        """
        from net_config.alaxala.ax3k.cli import interact_pattern, last_line, prompt_body

        cli = self.cli
        if cli.conn is None:
            return {'code': 1, 'msg': '[Error] Not logged in', 'output': ''}

        timeout = timeout or DEFAULT_TIMEOUT
        name = cli.ax_info.prompt_name
        pattern = interact_pattern(USERNAME_PROMPT, PASSWORD_PROMPT, prompt_body(name, '#'))
        cmd = build_command(ftp_addr, filename, no_software)

        outputs: list[str] = []

        let = cli.send_interactive([(cmd, pattern, False)])
        if let['code'] != 0:
            return let
        outputs.append(let['output'])

        # ユーザー名 → パスワードの順に聞かれる。パスワード入力後はFTP転送の
        # 完了までプロンプトが返らないため、長いタイムアウトで待つ。
        for _ in range(2):
            tail = last_line(let['output']).strip()
            if _USERNAME_RE.match(tail):
                let = cli.send_interactive([(ftp_user, pattern, True)])
            elif _PASSWORD_RE.match(tail):
                let = cli.send_interactive([(ftp_password, pattern, True)], timeout=timeout)
            else:
                break
            if let['code'] != 0:
                return let
            outputs.append(let['output'])

        output = '\n'.join(outputs)
        if _SUCCESS_RE.search(output):
            return {'code': 0, 'msg': 'Backup information success!', 'output': output}

        reasons = [ln.strip() for ln in output.replace('\r', '').split('\n')
                   if _FAILURE_LINE_RE.search(ln) or ln.strip().startswith('%')]
        reason = ' / '.join(reasons) if reasons else f'unexpected response {last_line(output).strip()!r}'
        return {'code': 1, 'msg': f'[Error] backup ftp: {reason}', 'output': output}
