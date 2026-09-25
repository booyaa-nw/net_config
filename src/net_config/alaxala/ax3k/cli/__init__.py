"""Alaxala AX3000シリーズ(AX3660S等)へのCLI操作(scrapliベース)。

`net_config.ftnt.faz.cli.FazCli`と同じ設計思想(カテゴリ別の名前空間オブジェクト、
`{'code', 'msg', 'output'}`形式の戻り値規約、scrapliの`GenericDriver`+`paramiko`
transport)を踏襲した、Alaxala向けの独立した実装(2026-09-23追加、ユーザー依頼)。
FortiOS系とはCLI体系がまったく異なるため、`FgtCli`/`FazCli`とはコードを共有しない。

## ログイン後の初期処理

1. `set terminal pager disable`でページャを無効化する(ユーザー指定)。
   FortiOS系の`| grep .*`付与方式は使わない。
2. `enable`で装置管理者モードへ移行する。enableパスワードは装置により
   「無し(即`#`プロンプト)」「あり(`Password:`を聞かれる)」の両方があり得る
   (ユーザー指定)。どちらになるかは装置の応答で判断する(`enable()`参照)。
   パスワード誤りの場合は`Sorry`と表示されて`>`プロンプトに戻るため、
   ログイン失敗として扱う。
3. `show version`でモデル・ソフトウェアバージョンを取得する(`get_node_info()`)。

## プロンプトと完了判定

AXのプロンプトは`<装置名>>`(一般ユーザーモード)/`<装置名>#`(装置管理者モード)、
コンフィグモードでは`<装置名>(config)#`のようになる。未保存のコンフィグがある場合、
先頭に`!`が付くことがある(`!ax3660s-01#`)ため、これも許容する。

ログイン直後は任意の装置名にマッチする緩いパターン(`AX_PROMPT_PATTERN`)で
プロンプトを待ち、`get_prompt()`で実際の装置名(`AxInfo.prompt_name`)が判明した
時点で、**その装置名に限定した行頭アンカー付きのパターンに差し替える**
(`strict_prompt_pattern()`)。`show tech-support`は数MB規模の自由形式テキストを
出力するため(ユーザー提供の実機サンプルで約3.3MB・約4分)、FortiOSの
`execute tac report`で実際に起きた「レポート内の偶然の一致による早すぎる完了判定」
(`net_config.ftnt.fgt.cli.execute.tac_report`参照)を最初から避けるための設計。
実機サンプルでは、`KEY 09/23 14:18:36 nwadmin(ttyp0):ax3660s-01# show tech-support`
のようにプロンプト文字列を行の途中に含む行はあるが、行頭から始まるものは
最終プロンプト以外に無いことを確認済み。

## 対話的なコマンド(enable / show tech-support / backup ftp)

これらは途中でパスワード等の入力を求められ、かつ装置の設定次第で求められない
場合もあるため、scrapliの`send_interactive()`を「1入力ずつ」呼び出し、応答の
最終行を見て次の入力を決める、という形で分岐させている(`send_interactive()`)。
`send_interactive()`に渡す期待応答は`^...$`で囲んだ場合のみ正規表現として
扱われる、というscrapliの仕様(`net_config.ftnt.fgt.cli`の
`SSH_PASSWORD_PROMPT_PATTERN_INTERACT`の経緯参照)に従い、全て`^(?:A|B|...)$`
という形のパターンにしている。
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from scrapli.driver.generic import GenericDriver
from scrapli.exceptions import ScrapliException

from net_config.alaxala.ax3k.model.ax_info import AxInfo
from net_config.alaxala.ax3k.cli.show import Show
from net_config.alaxala.ax3k.cli.backup import Backup

logging.getLogger('paramiko').setLevel(logging.CRITICAL)

# ログイン直後(装置名が未確定の間)だけ使う、緩いプロンプトパターン。
AX_PROMPT_PATTERN = r"^!?[\w\-\.]+(?:\([\w\-\.]+\))?\s*[#>]\s*$"

# get_prompt()の結果から装置名を取り出す。
_PROMPT_NAME_RE = re.compile(r"^!?([\w\-\.]+)(?:\([\w\-\.]+\))?\s*([#>])\s*$")

ENABLE_PASSWORD_PROMPT = r"Password:\s*"

ERROR_PATTERNS = [
    # AX系のCLIエラーメッセージは"% "で始まる(例: "% Command not authorized.")。
    re.compile(r'(?m)^%\s'),
]


def _result(code: int = 0, msg: str = '', output: str = '') -> dict:
    return {'code': code, 'msg': msg, 'output': output}


def _detect_error(output: str) -> Optional[str]:
    for pattern in ERROR_PATTERNS:
        m = pattern.search(output)
        if m:
            line_end = output.find('\n', m.start())
            return output[m.start(): line_end if line_end >= 0 else None].strip()
    return None


def prompt_body(name: str, marks: str = '#>') -> str:
    """装置名限定のプロンプト本体(アンカー無し)。`marks`は許容するモード記号。"""
    return rf"!?{re.escape(name)}(?:\([\w\-\.]+\))?\s*[{re.escape(marks)}]\s*"


def strict_prompt_pattern(name: str, marks: str = '#>') -> str:
    """装置名限定・行頭アンカー付きのプロンプトパターン(`comms_prompt_pattern`用)。"""
    return rf"^{prompt_body(name, marks)}$"


def interact_pattern(*alternatives: str) -> str:
    """`send_interactive()`用に、複数の候補を`^(?:A|B|...)$`形式にまとめる。"""
    return '^(?:' + '|'.join(alternatives) + ')$'


def last_line(output: str) -> str:
    """出力の最終行(空行を除く)を返す。対話コマンドの分岐判定に使う。"""
    for line in reversed(output.replace('\r', '').split('\n')):
        if line.strip():
            return line
    return ''


class AxCli:
    """Alaxala AX3000シリーズへのCLI操作。scrapliの`GenericDriver`を保持するラッパー。"""

    def __init__(self, ax_info: Optional[AxInfo] = None, timeout: float = 30.0):
        self.ax_info = ax_info or AxInfo()
        self.timeout = timeout

        self.conn: Optional[GenericDriver] = None

        self.show = Show(self)
        self.backup = Backup(self)

    # ------------------------------------------------------------------
    # 接続ライフサイクル
    # ------------------------------------------------------------------
    def set_target(self, addr, user, password, enable_password='', alias='', ssh_port=22,
                   timeout=None) -> dict:
        self.ax_info.addr = addr
        self.ax_info.user = user
        self.ax_info.password = password
        self.ax_info.enable_password = enable_password
        self.ax_info.alias = alias
        self.ax_info.ssh_port = ssh_port
        self.timeout = timeout or self.timeout
        return _result(msg=f'CLI Set to {addr}, user: {user}')

    @property
    def enable_password(self) -> str:
        return self.ax_info.enable_password or self.ax_info.password

    def login(self, node_info: bool = True) -> dict:
        """SSHログイン → pager無効化 → enable →(node_info時)show version。"""
        info = self.ax_info
        self.conn = GenericDriver(
            host=info.addr,
            port=info.ssh_port,
            auth_username=info.user,
            auth_password=info.password,
            auth_strict_key=False,
            ssh_config_file=False,
            timeout_socket=self.timeout,
            timeout_transport=self.timeout,
            timeout_ops=self.timeout,
            comms_prompt_pattern=AX_PROMPT_PATTERN,
            transport='paramiko',
        )

        try:
            self.conn.open()
            prompt = self.conn.get_prompt()
        except (ScrapliException, OSError) as e:
            self.conn = None
            return _result(code=1, msg=f'[Error] Failed to login {info.addr}: {e}')

        m = _PROMPT_NAME_RE.match(prompt.strip())
        if not m:
            self.logout()
            return _result(code=1, msg=f'[Error] Unexpected prompt from {info.addr}: {prompt!r}')
        info.prompt_name = m.group(1)
        info.enabled = m.group(2) == '#'
        self.conn.comms_prompt_pattern = strict_prompt_pattern(info.prompt_name)

        let = self.execute_command('set terminal pager disable')
        if let['code'] != 0:
            self.logout()
            return _result(code=1, msg=f'[Error] set terminal pager disable: {let["msg"]}')

        if not info.enabled:
            let = self.enable()
            if let['code'] != 0:
                self.logout()
                return let

        if node_info and not info.node_info_flg:
            let = self.get_node_info()
            if let['code'] != 0:
                self.logout()
                return let
            info.node_info_flg = True

        return _result(msg=f'login to {info.prompt_name}', output=prompt)

    def logout(self) -> dict:
        let = _result()
        if self.conn is not None:
            try:
                self.conn.close()
                let['msg'] = f'logout from {self.ax_info.prompt_name or self.ax_info.addr}'
            except Exception as e:
                let = _result(code=1, msg=f'[Error] logout failed, force closed: {e}')
            finally:
                self.conn = None
        return let

    close = logout

    # ------------------------------------------------------------------
    # 装置管理者モード
    # ------------------------------------------------------------------
    def enable(self) -> dict:
        """`enable`で装置管理者モードへ移行する。

        - パスワード無し: `enable`の直後に`#`プロンプト。
        - パスワードあり: `Password:`に対してenableパスワードを入力し、`#`プロンプト。
        - パスワード誤り: `Sorry`の後`>`プロンプトに戻る → 失敗扱い。
        """
        name = self.ax_info.prompt_name
        pattern = interact_pattern(ENABLE_PASSWORD_PROMPT, prompt_body(name))
        let = self.send_interactive([('enable', pattern, False)])
        if let['code'] != 0:
            return let

        output = let['output']
        tail = last_line(output)
        if tail.strip().lower() == 'password:':
            let = self.send_interactive([
                (self.enable_password, strict_prompt_pattern(name), True),
            ])
            if let['code'] != 0:
                return let
            output = let['output']
            tail = last_line(output)

        if tail.rstrip().endswith('#'):
            self.ax_info.enabled = True
            return _result(msg='enabled', output=output)

        if 'sorry' in output.lower():
            return _result(code=1, msg='[Error] enable failed: wrong enable password (Sorry)', output=output)
        return _result(code=1, msg=f'[Error] enable failed: unexpected response {tail!r}', output=output)

    # ------------------------------------------------------------------
    # コマンド実行
    # ------------------------------------------------------------------
    def execute_command(self, cmd: str, timeout: float = None, detect_errors: bool = True) -> dict:
        if self.conn is None:
            return _result(code=1, msg='[Error] Not logged in')

        timeout = timeout or self.timeout
        try:
            response = self.conn.send_command(cmd, timeout_ops=timeout)
        except Exception as e:
            return _result(code=1, msg=f'[Error] execute command [{cmd}]: {e}')

        output = response.result
        let = _result(output=output)

        if detect_errors:
            error_line = _detect_error(output)
            if error_line:
                let['code'] = 1
                let['msg'] = f'[Error] {cmd}: {error_line}'

        return let

    def send_interactive(self, events: list, timeout: float = None) -> dict:
        """scrapliの`send_interactive()`の薄いラッパー(例外を戻り値規約に変換する)。

        `events`は`(入力, 期待応答パターン, 非表示入力か)`のタプルのリスト。
        期待応答パターンは`^...$`で囲んだ正規表現にすること(モジュールdocstring参照)。
        """
        if self.conn is None:
            return _result(code=1, msg='[Error] Not logged in')

        timeout = timeout or self.timeout
        try:
            response = self.conn.send_interactive(interact_events=events, timeout_ops=timeout)
        except Exception as e:
            first = events[0][0] if events and not (len(events[0]) > 2 and events[0][2]) else '***'
            return _result(code=1, msg=f'[Error] interactive [{first}]: {e}')
        return _result(output=response.result)

    # ------------------------------------------------------------------
    # ノード情報取得
    # ------------------------------------------------------------------
    def get_node_info(self) -> dict:
        """`show version`を実行し、`self.ax_info`にモデル・バージョンを反映する。"""
        let = self.show.version.get()
        if let['code'] != 0:
            return let
        v = self.show.version
        self.ax_info.model = v.model
        self.ax_info.software = v.software
        self.ax_info.version = v.version
        return let
