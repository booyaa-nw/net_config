"""FortiGateへのCLI操作(scrapliベース)。

`paramiko` + `paramiko_expect`による旧実装
(`D:\\opt\\work\\phy\\booyaa\\src\\booyaa\\ftnt\\fg\\cli` /
`D:\\opt\\work\\phy\\booyaa\\src\\booyaa\\ftnt\\fgt\\cli`)を、SSHライブラリを
`scrapli`に置き換えて再実装したもの。設計思想(get/showのカテゴリ分け、
`{'code', 'msg', 'output'}`形式の戻り値規約)は踏襲している。

## `more`ページャの回避について

`scrapli_community`のFortinetドライバは、ページャ回避のために内部で
`config system console` / `set output standard` / `end`というコンフィグ変更を行う。
本番機・read onlyユーザーへの影響を避けるため、本実装ではこれを使わず、
`get`/`show`系コマンドの末尾に`| grep .*`を自動付与する方式で回避する
(`execute_command_no_page()`)。コンフィグは一切変更しない。

## 多段SSHについて

Secondary(HA)ノードやFortiLink管理スイッチへのアクセスは、scrapliのトランスポート層の
プロキシ機能(ProxyJump相当)ではなく、FortiGate CLIセッション内から`execute ssh`/
`execute ha manage`コマンドを送り、同一チャネル上でネストしたログイン
プロンプトを`send_interactive()`で待ち受けるという、アプリケーションレベルの
多段化で実現する(旧実装の`paramiko_expect`ベースの`execute_ssh()`と考え方は同じ)。

## transportについて

scrapliの既定transport(`system`)は内部でUnixのpty(`ptyprocess`)を使うため
**Windowsでは使用できない**(`ScrapliUnsupportedPlatform`が送出される)。
開発機がWindows(dev-pc)であるため、本実装ではクロスプラットフォームな
`paramiko`transportを明示的に指定している。

## paramikoの"Socket exception"ログについて(2026-09-16対応)

`paramiko`transportでは、接続クローズ時にバックグラウンドの`Transport`スレッドが
ソケットの後始末で例外を検出すると、`paramiko.transport`ロガーへERRORレベルで
ログを出す実装になっている。Windows環境ではこれが
`Socket exception: ソケット以外のものに対して操作を実行しようとしました。(10038)`
(WSAENOTSOCK)としてほぼ毎回(成功・失敗を問わず)出力されることを実機で確認した。
接続のクローズ処理自体には影響しない既知の無害な事象のため、アプリケーション側で
ロギングを設定していないと`logging.lastResort`ハンドラ経由で標準エラーに出てしまう。
本モジュールをimportした時点で`paramiko`loggerのレベルを`CRITICAL`に引き上げ、
このノイズを抑制する。

## Secondaryログインのタイムアウトについて(2026-09-16、根本原因を特定・修正)

`--debug-log`(`net_config.debug.enable_debug_logging()`)で取得したログにより、
`login_secondary()`の`send_interactive()`が"admin@169.254.0.2's password: "という
パスワードプロンプトを実際に受信していながら、それを検出できずタイムアウトして
いたことが判明した。原因はscrapli自身の`Channel._get_prompt_pattern()`の仕様:
`send_interactive()`/`send_inputs_interact()`に渡す"expected response"文字列は、
**`^`で始まり`$`で終わる場合のみ正規表現として扱われ(かつ`re.M | re.I`が自動付与
される)、それ以外の場合は`re.escape()`されたリテラル文字列として扱われる**
(scrapliのソース: `channel/base_channel.py`の`_get_prompt_pattern()`)。

旧来の`SSH_PASSWORD_PROMPT_PATTERN = r"(?i)password:\\s*$"`・`FGT_PROMPT_PATTERN`は
どちらも`^`から始まっていないため、`comms_prompt_pattern`(通常のプロンプト待受、
こちらは常に正規表現として扱われる)として使う分には問題なかったが、
`execute_ssh()`/`login_secondary()`の`interact_events`に渡す際は**文字列全体が
そのままリテラル一致対象になってしまい、実機の出力とは絶対に一致しない**という
不具合があった(手動SSHでは当然ながらプロンプトを正しく検出できるため、
「手動では成功するのに自動化コードだけタイムアウトする」という症状と一致する)。

対策として、`interact_events`専用に`^`...`$`で囲んだ別名の定数
(`SSH_PASSWORD_PROMPT_PATTERN_INTERACT`/`FGT_PROMPT_PATTERN_INTERACT`)を用意し、
`execute_ssh()`/`login_secondary()`ではこちらを使うようにした。

## TAC report(`execute tac report`)の取得について(2026-09-16追加)

ユーザーへのヒアリングにより、`execute tac report`は`get`/`show`系コマンドとは
挙動が異なることが判明した: moreページャの対象外の例外コマンドで`--More--`は
出ないが、末尾へ`|`(grep等)を付与するとエラーになる。そのため、
`execute_command_no_page()`(`| grep .*`付与)は使わず、生コマンドをそのまま
送信する`execute_command()`を使う(`net_config.ftnt.fgt.cli.execute.TacReport`)。
生成に数分かかることがあるため、デフォルトタイムアウトも他コマンドより
長く(300秒)設定している。
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from scrapli.driver.generic import GenericDriver
from scrapli.exceptions import ScrapliException

from net_config.ftnt.fgt.model.fgt_info import FgtInfo
from net_config.ftnt.fgt.cli.get import Get
from net_config.ftnt.fgt.cli.show import Show
from net_config.ftnt.fgt.cli.execute import Execute

# paramiko transportのバックグラウンドスレッドが接続クローズ時に出す
# "Socket exception"等のERRORログ(Windowsで頻発、実害無し)を抑制する。
# アプリケーション側でロギングを個別設定したい場合は、本モジュールimport後に
# 明示的にlevelを上書きすれば良い。
logging.getLogger('paramiko').setLevel(logging.CRITICAL)


# FortiOS CLIのプロンプト。例:
#   "FGT01 # "
#   "FGT01 (root) # "
# `comms_prompt_pattern`(GenericDriverの通常のプロンプト待受)用。こちらは
# scrapli側で常に正規表現として扱われるため、`^`/`$`で囲む必要はない。
FGT_PROMPT_PATTERN = r"[\r\n]?[\w\-\.]+\s*(?:\([\w\-\.]+\))?\s*#\s*$"

# execute ssh / execute ha manage 実行時のパスワードプロンプト。
# 単体でre.search()する場合や、ログ表示用に使う(interact_eventsには使わない)。
SSH_PASSWORD_PROMPT_PATTERN = r"(?i)password:\s*$"

# `send_interactive()`/`execute_ssh()`/`login_secondary()`の`interact_events`に
# 渡す"expected response"用。scrapliの`Channel._get_prompt_pattern()`は、
# 渡された文字列が"^"で始まり"$"で終わる場合のみ正規表現として扱う
# (`re.M | re.I`付きでコンパイルされる)。それ以外はリテラル文字列として
# `re.escape()`されてしまうため、必ずこちらの"^...$"形式の変種を使うこと
# (2026-09-16、Secondaryログインのタイムアウトの根本原因。モジュール先頭の
# docstring「Secondaryログインのタイムアウトについて」参照)。
SSH_PASSWORD_PROMPT_PATTERN_INTERACT = r"^.*password:\s*$"
FGT_PROMPT_PATTERN_INTERACT = r"^" + FGT_PROMPT_PATTERN

# コマンド実行結果からエラーを検出するためのキーワード(旧実装のERROR_PROMPTを踏襲)
ERROR_PATTERNS = [
    re.compile(r'(?i)command fail'),
    re.compile(r'(?i)return code'),
    re.compile(r'(?i)unknown action'),
    re.compile(r'(?i)could not manage member'),
    re.compile(r'(?i)please try again'),
    re.compile(r'(?i)connection closed'),
    re.compile(r'(?i)no route to host'),
    re.compile(r'(?i)reset by peer'),
]


def _result(code: int = 0, msg: str = '', output: str = '') -> dict:
    """旧実装から踏襲した戻り値規約: {'code', 'msg', 'output'}。"""
    return {'code': code, 'msg': msg, 'output': output}


def _detect_error(output: str) -> Optional[str]:
    for pattern in ERROR_PATTERNS:
        if pattern.search(output):
            return pattern.pattern
    return None


class FgtCli:
    """FortiGateへのCLI操作。scrapliの`GenericDriver`を保持するラッパー。"""

    def __init__(self, fgt_info: Optional[FgtInfo] = None, timeout: float = 30.0):
        self.fgt_info = fgt_info or FgtInfo()
        self.timeout = timeout

        self.conn: Optional[GenericDriver] = None

        self.get = Get(self)
        self.show = Show(self)
        self.execute = Execute(self)

    # ------------------------------------------------------------------
    # 接続ライフサイクル
    # ------------------------------------------------------------------
    def set_target(self, fgt_addr, fgt_user, fgt_password, fgt_alias='', fgt_hostname='',
                    fgt_ssh_port=22, fgt_https_port=443, timeout=None) -> dict:
        self.fgt_info.addr = fgt_addr
        self.fgt_info.user = fgt_user
        self.fgt_info.password = fgt_password
        self.fgt_info.alias = fgt_alias
        self.fgt_info.hostname = fgt_hostname
        self.fgt_info.ssh_port = fgt_ssh_port
        self.fgt_info.https_port = fgt_https_port
        self.timeout = timeout or self.timeout

        return _result(msg=f'CLI Set to {self.fgt_info.addr}, user: {self.fgt_info.user}')

    def login(self, addr=None, user=None, ssh_port=None, password=None, timeout=None,
              node_info: bool = True) -> dict:
        addr = addr or self.fgt_info.addr
        user = user or self.fgt_info.user
        ssh_port = ssh_port or self.fgt_info.ssh_port
        password = password or self.fgt_info.password
        timeout = timeout or self.timeout

        self.conn = GenericDriver(
            host=addr,
            port=ssh_port,
            auth_username=user,
            auth_password=password,
            auth_strict_key=False,
            ssh_config_file=False,
            timeout_socket=timeout,
            timeout_transport=timeout,
            timeout_ops=timeout,
            comms_prompt_pattern=FGT_PROMPT_PATTERN,
            transport='paramiko',
        )

        try:
            self.conn.open()
        except (ScrapliException, OSError) as e:
            self.conn = None
            return _result(code=1, msg=f'[Error] Failed to login {addr}: {e}')

        let = _result(output=self.conn.get_prompt())

        if node_info and not self.fgt_info.node_info_flg:
            let = self.get_node_info()
            if let['code'] == 0:
                self.fgt_info.node_info_flg = True

        return let

    def logout(self, timeout: float = 5.0) -> dict:
        let = _result()
        if self.conn is not None:
            try:
                self.conn.close()
                let['msg'] = f'logout from {self.fgt_info.hostname or self.fgt_info.addr}'
            except Exception as e:
                let = _result(code=1, msg=f'[Error] logout failed, force closed: {e}')
            finally:
                self.conn = None
        return let

    close = logout

    # ------------------------------------------------------------------
    # コマンド実行
    # ------------------------------------------------------------------
    def execute_command(self, cmd: str, timeout: float = None, detect_errors: bool = True) -> dict:
        """任意のコマンドをそのまま実行する(ページャ回避のサフィックスは付与しない)。

        `execute ssh ...`のように末尾へのパイプ付与がコマンドの意味を変えて
        しまうものはこちらを使う。

        Args:
            detect_errors: `ERROR_PATTERNS`(`command fail`等)による出力全体の
                エラーキーワード検出を行うかどうか。既定は`True`。`execute tac
                report`のように、正常な出力自体に"Command fail. Return code -1"
                等の文言が(そのレポート内で実行される個々の診断サブコマンドの
                結果として)大量に含まれるコマンドでは、`False`を指定して
                このヒートリスティックを無効化すること(2026-09-16、実機で
                誤検出を確認。`net_config.ftnt.fgt.cli.execute.tac_report`
                参照)。
        """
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
            error_word = _detect_error(output)
            if error_word:
                let['code'] = 1
                let['msg'] = f'[Error] {cmd}: matched {error_word!r} in output'

        return let

    def execute_command_no_page(self, cmd: str, timeout: float = None) -> dict:
        """`get`/`show`系コマンド用。末尾に`| grep .*`を付与してmoreページャを回避する。"""
        return self.execute_command(f'{cmd} | grep .*', timeout=timeout)

    # ------------------------------------------------------------------
    # 多段SSH(Secondary / 将来のMSW接続で共用)
    # ------------------------------------------------------------------
    def execute_ssh(self, addr: str, user: str, password: str, port: int = 22,
                     timeout: float = None) -> dict:
        """FortiGate CLIセッション内から`execute ssh`で他ノードへ多段SSHする。

        戻り値の`output`にはSSH確立後の出力(ログインバナー等)が入る。成功可否は
        接続先プロンプトが得られたかどうかで判定する。
        """
        if self.conn is None:
            return _result(code=1, msg='[Error] Not logged in')

        timeout = timeout or self.timeout
        cmd = f'execute ssh {user}@{addr}' if port == 22 else f'execute ssh {user}@{addr} {port}'

        try:
            response = self.conn.send_interactive(
                interact_events=[
                    (cmd, SSH_PASSWORD_PROMPT_PATTERN_INTERACT, False),
                    (password, FGT_PROMPT_PATTERN_INTERACT, True),
                ],
                timeout_ops=timeout,
            )
        except Exception as e:
            return _result(code=1, msg=f'[Error] execute_ssh to {addr}: {e}')

        output = response.result
        let = _result(output=output)

        error_word = _detect_error(output)
        if error_word:
            let['code'] = 1
            let['msg'] = f'[Error] execute_ssh to {addr}: matched {error_word!r} in output'
            return let

        # 念のため、接続先が自分自身(FGT)のプロンプトのままになっていないか確認する
        my_prompt = re.compile(rf'[\r\n]?{re.escape(self.fgt_info.hostname)}\s*(?:\([\w\-\.]+\))?\s*#\s*$')
        if self.fgt_info.hostname and my_prompt.search(output):
            let['code'] = 1
            let['msg'] = f'[Error] execute_ssh to {addr}: prompt still shows own hostname'
            return let

        let['msg'] = f'ssh login to {addr}'
        return let

    def login_secondary(self, secondary_user: str = None, secondary_password: str = None,
                         timeout: float = None) -> dict:
        """HA Secondaryノードへログインする(`execute ha manage <cluster_index> <user>`)。

        Secondaryのcluster indexは`get.system_ha_status`で事前に取得しておく必要がある
        (`get_node_info()`が内部で呼び出す)。
        """
        if self.conn is None:
            return _result(code=1, msg='[Error] Not logged in')

        secondary_user = secondary_user or self.fgt_info.user
        secondary_password = secondary_password or self.fgt_info.password
        timeout = timeout or self.timeout

        if not self.fgt_info.exsist_secondary:
            return _result(code=1, msg='[Error] No secondary node available')

        cluster_index = self.fgt_info.secondary_cluster_index

        if self.fgt_info.vdom_mode == 'multi-vdom':
            let = self.config_global()
            if let['code'] != 0:
                return let

        cmd = f'execute ha manage {cluster_index} {secondary_user}'
        try:
            response = self.conn.send_interactive(
                interact_events=[
                    (cmd, SSH_PASSWORD_PROMPT_PATTERN_INTERACT, False),
                    (secondary_password, FGT_PROMPT_PATTERN_INTERACT, True),
                ],
                timeout_ops=timeout,
            )
        except Exception as e:
            return _result(code=1, msg=f'[Error] login_secondary: {e}')

        output = response.result
        let = _result(output=output)

        error_word = _detect_error(output)
        if error_word:
            let['code'] = 1
            let['msg'] = f'[Error] login_secondary: matched {error_word!r} in output'
            return let

        let['msg'] = f'Login to secondary ({self.fgt_info.secondary_hostname})'
        return let

    def logout_secondary(self, timeout: float = 5.0) -> dict:
        """Secondaryノードからログアウトし、Primary側のCLIに戻る。"""
        let = self.execute_command('exit', timeout=timeout)
        if self.fgt_info.vdom_mode == 'multi-vdom':
            let = self.end_global()
        return let

    # ------------------------------------------------------------------
    # VDOM / global モード
    # ------------------------------------------------------------------
    def config_global(self, timeout: float = None) -> dict:
        let = self.execute_command('config global', timeout=timeout)
        if let['code'] != 0:
            let['msg'] = f'[Error] Failed config global: {let["msg"]}'
        return let

    def end_global(self, timeout: float = None) -> dict:
        let = self.execute_command('end', timeout=timeout)
        if let['code'] != 0:
            let['msg'] = f'[Error] Failed end global: {let["msg"]}'
        return let

    def config_vdom(self, vdom_name: str = None, timeout: float = None) -> dict:
        vdom_name = vdom_name or self.fgt_info.manage_vdom
        let = self.execute_command(f'config vdom {vdom_name}', timeout=timeout)
        if let['code'] != 0:
            let['msg'] = f'[Error] Failed config vdom {vdom_name}: {let["msg"]}'
        return let

    def end_vdom(self, timeout: float = None) -> dict:
        let = self.execute_command('end', timeout=timeout)
        if let['code'] != 0:
            let['msg'] = f'[Error] Failed end vdom: {let["msg"]}'
        return let

    # ------------------------------------------------------------------
    # ノード情報取得
    # ------------------------------------------------------------------
    def get_node_info(self) -> dict:
        """`get system status`と`get system ha status`を実行し、`self.fgt_info`に反映する。"""
        let = self.get.system_status.get()
        if let['code'] != 0:
            return let

        status = self.get.system_status
        self.fgt_info.hostname = status.hostname
        self.fgt_info.serial = status.serial
        self.fgt_info.model = status.model
        self.fgt_info.major = status.major
        self.fgt_info.minor = status.minor
        self.fgt_info.patch = status.patch
        self.fgt_info.build = status.build
        self.fgt_info.version = status.version
        self.fgt_info.manage_vdom = status.manage_vdom
        self.fgt_info.vdom_mode = status.vdom_mode
        self.fgt_info.ha_mode = status.ha_mode
        self.fgt_info.ha_role = status.ha_role

        # HA(standalone以外)の場合のみ、Secondary情報を取得する
        if self.fgt_info.ha_mode and self.fgt_info.ha_mode != 'standalone':
            if self.fgt_info.vdom_mode == 'multi-vdom':
                glet = self.config_global()
                if glet['code'] != 0:
                    return glet

            let = self.get.system_ha_status.get(own_hostname=self.fgt_info.hostname)

            if self.fgt_info.vdom_mode == 'multi-vdom':
                self.end_global()

            if let['code'] != 0:
                return let

            ha_status = self.get.system_ha_status
            self.fgt_info.exsist_secondary = ha_status.exist_secondary
            self.fgt_info.secondary_hostname = ha_status.secondary_hostname
            self.fgt_info.secondary_serial = ha_status.secondary_serial
            self.fgt_info.secondary_cluster_index = ha_status.secondary_cluster_index
            self.fgt_info.cluster_index = ha_status.primary_cluster_index

        return let

    def get_switch_list(self) -> dict:
        """`execute switch-controller get-conn-status`を実行し、`self.fgt_info.msw_list`に反映する。

        MSW(FortiLink管理スイッチ)バックアップ機能(2026-09-22追加)向け。`get_node_info()`
        (`login()`が既定で呼ぶ)には含めていない: FGT本体のみのバックアップでは不要な
        コマンド発行を避ける設計方針(`get_node_info()`がHA状態を無条件には取りに行かない
        のと同じ考え方)のため、MSWバックアップを行う場合に呼び出し側が明示的に呼ぶ。

        戻り値は{'code', 'msg', 'output'}(生の実行結果)。パース結果(`MswConnStatus`の
        リスト)は`self.fgt_info.msw_list`と`self.execute.switch_controller_conn_status.msw_list`
        の両方から参照できる(後者は生の`raw_output`も保持している)。
        """
        let = self.execute.switch_controller_conn_status.get()
        self.fgt_info.msw_list = self.execute.switch_controller_conn_status.msw_list
        return let
