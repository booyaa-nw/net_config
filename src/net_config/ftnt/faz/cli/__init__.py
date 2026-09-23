"""FortiAnalyzer(FAZ)へのCLI操作(scrapliベース)。

`net_config.ftnt.fgt.cli.FgtCli`と同じ設計思想(get/showのカテゴリ分け、
`{'code', 'msg', 'output'}`形式の戻り値規約、scrapliの`GenericDriver`+`paramiko`
transport)を踏襲した、FortiAnalyzer向けの独立した実装。FAZはFGTと同じFortiOS
ファミリーのCLI(プロンプト書式も`<hostname> # `で同一)だが、HA/VDOM/MSWの
いずれも今回のバックアップ用途では扱わないため、`FgtCli`を継承せず、あえて
独立したクラスとして実装している(将来FAZ固有の操作が増えても`FgtCli`側の
複雑さに引きずられないようにするための判断。`net_config.ftnt.msw.cli.MswCli`が
`FgtCli`を継承ではなくコンポジションで扱っているのと同じ設計上の理由)。

## paramikoの"Socket exception"ログについて

`net_config.ftnt.fgt.cli`と同じ理由(接続クローズ時にparamikoのバックグラウンド
スレッドが無害なERRORログを出す)で、本モジュールでも`paramiko`ロガーを
`CRITICAL`に固定する。`net_config.ftnt.fgt.cli`が既にimportされていれば
この設定は既に行われているが、`net_config.ftnt.faz`単体でimportされた場合にも
同じ抑制が効くよう、冪等な操作として本モジュールでも設定している。

## `execute_command_no_page()`(FGT/MSWにはある`| grep .*`付与メソッド)を実装していない理由

FGT/MSWの`FgtCli`/`MswCli`には、`more`ページャ回避のため`| grep .*`を末尾に
自動付与する`execute_command_no_page()`があるが、本クラスには**意図的に実装していない**。

2026-09-23、実機(ユーザーの試験環境)で`get system status | grep .*`を実行したところ
`command parse error before '|'`が返り、パイプ構文自体を受け付けないことが判明した
(FGT/MSWでは同じ構文が普通に通る)。`show`(コンフィグバックアップ)に`| grep .*`を
付与しないのは以前からユーザー指定だったが、当時は理由未確認だった
(`net_config.ftnt.faz.cli.show`参照) — 今回の`get system status`での発見により、
FAZのCLIはそもそもパイプ構文に対応していない、という理解に変わった。そのため
`get.system_status`(`cli/get/system_status.py`)も含め、本モジュール配下では
一律`execute_command()`(パイプ無し)のみを使う。`command parse error`を
`ERROR_PATTERNS`に追加してあるのも、今後同様の構文を誤って使ってしまった場合に
(ホスト名が空欄のまま`unknown`として保存される、のように)静かに失敗するのではなく
エラーとして検出できるようにするための対策。
"""
from __future__ import annotations

import logging
import re
from typing import Optional

from scrapli.driver.generic import GenericDriver
from scrapli.exceptions import ScrapliException

from net_config.ftnt.faz.model.faz_info import FazInfo
from net_config.ftnt.faz.cli.get import Get
from net_config.ftnt.faz.cli.show import Show
from net_config.ftnt.faz.cli.execute import Execute

logging.getLogger('paramiko').setLevel(logging.CRITICAL)

# FortiAnalyzer CLIのプロンプト。例: "FAZ_VM # "。FGT側の`FGT_PROMPT_PATTERN`と
# 同じ形(VDOM相当の括弧付きサフィックスはFAZには無いが、パターン自体は任意なので
# 同じ正規表現をそのまま使って問題ない)。
FAZ_PROMPT_PATTERN = r"[\r\n]?[\w\-\.]+\s*(?:\([\w\-\.]+\))?\s*#\s*$"

ERROR_PATTERNS = [
    re.compile(r'(?i)command fail'),
    re.compile(r'(?i)return code'),
    re.compile(r'(?i)unknown action'),
    # 2026-09-23、実機で発見: FAZのCLIは`| grep .*`等のパイプ構文自体を受け付けず、
    # `command parse error before '|'`を返す(FGT/MSWでは同じ構文が普通に通る)。
    # `execute_command_no_page()`を廃止した経緯(本ファイル末尾のクラスdocstring
    # 参照)の直接の原因だが、今後同様の構文を誤って使ってしまった場合に静かに
    # 空文字列を返すのではなくエラーとして検出できるよう、ここにも追加しておく。
    re.compile(r'(?i)command parse error'),
]


def _result(code: int = 0, msg: str = '', output: str = '') -> dict:
    return {'code': code, 'msg': msg, 'output': output}


def _detect_error(output: str) -> Optional[str]:
    for pattern in ERROR_PATTERNS:
        if pattern.search(output):
            return pattern.pattern
    return None


class FazCli:
    """FortiAnalyzerへのCLI操作。scrapliの`GenericDriver`を保持するラッパー。"""

    def __init__(self, faz_info: Optional[FazInfo] = None, timeout: float = 30.0):
        self.faz_info = faz_info or FazInfo()
        self.timeout = timeout

        self.conn: Optional[GenericDriver] = None

        self.get = Get(self)
        self.show = Show(self)
        self.execute = Execute(self)

    # ------------------------------------------------------------------
    # 接続ライフサイクル
    # ------------------------------------------------------------------
    def set_target(self, faz_addr, faz_user, faz_password, faz_alias='', faz_hostname='',
                    faz_ssh_port=22, timeout=None) -> dict:
        self.faz_info.addr = faz_addr
        self.faz_info.user = faz_user
        self.faz_info.password = faz_password
        self.faz_info.alias = faz_alias
        self.faz_info.hostname = faz_hostname
        self.faz_info.ssh_port = faz_ssh_port
        self.timeout = timeout or self.timeout
        return _result(msg=f'CLI Set to {self.faz_info.addr}, user: {self.faz_info.user}')

    def login(self, addr=None, user=None, ssh_port=None, password=None, timeout=None,
              node_info: bool = True) -> dict:
        addr = addr or self.faz_info.addr
        user = user or self.faz_info.user
        ssh_port = ssh_port or self.faz_info.ssh_port
        password = password or self.faz_info.password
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
            comms_prompt_pattern=FAZ_PROMPT_PATTERN,
            transport='paramiko',
        )

        try:
            self.conn.open()
        except (ScrapliException, OSError) as e:
            self.conn = None
            return _result(code=1, msg=f'[Error] Failed to login {addr}: {e}')

        let = _result(output=self.conn.get_prompt())

        if node_info and not self.faz_info.node_info_flg:
            let = self.get_node_info()
            if let['code'] == 0:
                self.faz_info.node_info_flg = True

        return let

    def logout(self, timeout: float = 5.0) -> dict:
        let = _result()
        if self.conn is not None:
            try:
                self.conn.close()
                let['msg'] = f'logout from {self.faz_info.hostname or self.faz_info.addr}'
            except Exception as e:
                let = _result(code=1, msg=f'[Error] logout failed, force closed: {e}')
            finally:
                self.conn = None
        return let

    close = logout

    # ------------------------------------------------------------------
    # コマンド実行
    # ------------------------------------------------------------------
    def execute_command(self, cmd: str, timeout: float = None, detect_errors: bool = True,
                        strip_prompt: bool = True) -> dict:
        """コマンドを実行する。

        Args:
            strip_prompt: scrapliの`send_command()`にそのまま渡す(既定True、
                末尾のプロンプトを除去する通常の挙動)。`False`にする必要があるのは
                今のところ`execute.backup_all_settings`のみ(実行中だけ
                `comms_prompt_pattern`を出力中の特定文字列自身に差し替える手法を
                使っており、`strip_prompt=True`のままだとscrapliがその文字列を
                含む行を出力から除去してしまう。詳細は
                `net_config.ftnt.faz.cli.execute.backup_all_settings`参照)。
        """
        if self.conn is None:
            return _result(code=1, msg='[Error] Not logged in')

        timeout = timeout or self.timeout
        try:
            response = self.conn.send_command(cmd, timeout_ops=timeout, strip_prompt=strip_prompt)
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

    # ------------------------------------------------------------------
    # ノード情報取得
    # ------------------------------------------------------------------
    def get_node_info(self) -> dict:
        """`get system status`を実行し、`self.faz_info`に反映する。"""
        let = self.get.system_status.get()
        if let['code'] != 0:
            return let

        status = self.get.system_status
        self.faz_info.hostname = status.hostname
        self.faz_info.serial = status.serial
        self.faz_info.model = status.model
        self.faz_info.major = status.major
        self.faz_info.minor = status.minor
        self.faz_info.patch = status.patch
        self.faz_info.build = status.build
        self.faz_info.version = status.version

        return let
