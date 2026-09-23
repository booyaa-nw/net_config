"""Managed Switch(MSW、FortiLink管理スイッチ)へのCLI操作。

FortiGateのCLIセッション内から`execute ssh <user>@<msw_addr>`で多段SSHする
(`FgtCli.execute_ssh()`、"Secondary / 将来のMSW接続で共用"とdocstringで
明記されていた通りの用途)ことでMSWのCLIへアクセスする。旧実装
(`D:\\opt\\work\\phy\\booyaa\\src\\booyaa\\ftnt\\msw\\cli\\__init__.py`)は
`MswCli(FgtCli)`という継承+ `set_cli_fgt()`/`set_cli_msw()`によるget/show
名前空間の差し替えという方式だったが、今回はscrapliベースの新`FgtCli`が
既に多段SSH用のプリミティブ(`execute_ssh()`)を汎用メソッドとして持っている
ため、継承ではなく**既にログイン済みの`FgtCli`インスタンスをラップする**
コンポジション方式で再実装した。

## 接続の実体について

MSWへのSSHセッションは、FGT側と同じscrapli接続(`FgtCli.conn`)上で
アプリケーションレベルの多段化として張られる(`execute_ssh()`のdocstring
参照)。そのため`MswCli`は自前の`conn`を持たず、`self.fgt_cli.conn`への
プロパティ委譲として`self.conn`を公開している(`execute tac report`実行中の
`comms_prompt_pattern`一時差し替え等、FGT側と同じ低レベル操作をMSW側からも
行えるようにするため)。

## MSWの接続先アドレスについて

`execute switch-controller get-conn-status`で得られるIPアドレス
(`net_config.ftnt.fgt.cli.execute.switch_controller_conn_status.MswConnStatus.addr`)
を使う想定(旧実装のコメントにあった実機の例では`10.255.1.1`のような、FortiLink
内部セグメントのアドレスだった)。

## 実機確認済み(2026-09-22)

多段SSHログイン・`get system status`によるnode_info取得・`show`によるバックアップ
取得は、ユーザーの実機環境(FortiGate 172.31.100.207配下のFortiSwitch 2台)で
成功を確認済み(MSWのCLIプロンプト形式は`FGT_PROMPT_PATTERN_INTERACT`で問題なく
マッチしていた)。

## ログイン先スイッチの照合(ユーザー指定、2026-09-22)

多段SSH自体は成功していても、実際に意図したスイッチへログインできているかを
確認してほしいとの依頼があった。`login()`に`expected_serial`引数を追加し、
`get system status`(`node_info=True`時に実行、既定)で取得したシリアル番号と
突き合わせ、一致しない場合はログイン失敗として扱うようにした
(`config_backup.msw._backup_one_switch()`から、`execute switch-controller
get-conn-status`で事前に得ている`MswConnStatus.serial`を渡している)。
"""
from __future__ import annotations

from typing import Optional

from net_config.ftnt.fgt.cli import FgtCli
from net_config.ftnt.msw.cli.get import Get
from net_config.ftnt.msw.cli.show import Show
from net_config.ftnt.msw.cli.execute import Execute
from net_config.ftnt.msw.model.msw_info import MswInfo


def _result(code: int = 0, msg: str = '', output: str = '') -> dict:
    """`net_config.ftnt.fgt.cli`と同じ戻り値規約: {'code', 'msg', 'output'}。"""
    return {'code': code, 'msg': msg, 'output': output}


class MswCli:
    """Managed Switchへのcli操作。既にログイン済みの`FgtCli`をラップする。"""

    def __init__(self, fgt_cli: FgtCli, msw_info: Optional[MswInfo] = None, timeout: float = 30.0):
        self.fgt_cli = fgt_cli
        self.msw_info = msw_info or MswInfo()
        self.timeout = timeout

        self.get = Get(self)
        self.show = Show(self)
        self.execute = Execute(self)

    @property
    def conn(self):
        """FGT側と同一のscrapli接続(`FgtCli.conn`)への委譲。

        MSWは独自のTCPコネクションを持たず、FGT CLIセッション内の多段SSHで
        アクセスするため、接続オブジェクト自体はFGT側と共有する。
        """
        return self.fgt_cli.conn

    # ------------------------------------------------------------------
    # 接続ライフサイクル
    # ------------------------------------------------------------------
    def login(self, addr: str = None, user: str = None, password: str = None,
              port: int = None, timeout: float = None, node_info: bool = True,
              expected_serial: str = None) -> dict:
        """MSWへ多段SSHでログインする。呼び出し前提として、`fgt_cli`が既にFGTへ
        ログイン済みであること(`fgt_cli.conn is not None`)が必要。

        Args:
            expected_serial: ログイン先が想定通りのスイッチであることの確認用
                (ユーザー指定、2026-09-22)。`execute switch-controller
                get-conn-status`で事前に得ている`MswConnStatus.serial`を渡すと、
                ログイン後に`get system status`(`node_info=True`の場合に実行
                される)で得たシリアル番号と突き合わせ、一致しない場合はログイン
                失敗として扱う。`None`(既定)の場合は照合しない。`node_info=False`
                を指定した場合はシリアル番号自体を取得しないため、この照合は
                行われない(呼び出し側の責任で使い分ける)。
        """
        if self.fgt_cli.conn is None:
            return _result(code=1, msg='[Error] FortiGate is not logged in')

        self.msw_info.addr = addr or self.msw_info.addr
        self.msw_info.user = user or self.msw_info.user
        self.msw_info.password = password or self.msw_info.password
        self.msw_info.ssh_port = port or self.msw_info.ssh_port
        timeout = timeout or self.timeout

        let = self.fgt_cli.execute_ssh(
            addr=self.msw_info.addr,
            user=self.msw_info.user,
            password=self.msw_info.password,
            port=self.msw_info.ssh_port,
            timeout=timeout,
        )
        if let['code'] != 0:
            return let

        if node_info and not self.msw_info.node_info_flg:
            let = self.get_node_info()
            if let['code'] == 0:
                self.msw_info.node_info_flg = True

        if (expected_serial and let['code'] == 0 and self.msw_info.node_info_flg
                and self.msw_info.serial != expected_serial):
            return _result(
                code=1,
                msg=(
                    f"[Error] login: connected switch serial '{self.msw_info.serial}' "
                    f"does not match expected '{expected_serial}' "
                    "(multi-hop SSH may have landed on an unexpected device)"
                ),
                output=let.get('output', ''),
            )

        return let

    def logout(self, timeout: float = 5.0) -> dict:
        """MSWからログアウトし、FGT側のCLIプロンプトに戻る。"""
        return self.execute_command('exit', timeout=timeout)

    # ------------------------------------------------------------------
    # コマンド実行(FgtCli.connへの委譲)
    # ------------------------------------------------------------------
    def execute_command(self, cmd: str, timeout: float = None, detect_errors: bool = True) -> dict:
        return self.fgt_cli.execute_command(cmd, timeout=timeout or self.timeout, detect_errors=detect_errors)

    def execute_command_no_page(self, cmd: str, timeout: float = None) -> dict:
        return self.fgt_cli.execute_command_no_page(cmd, timeout=timeout or self.timeout)

    # ------------------------------------------------------------------
    # ノード情報取得
    # ------------------------------------------------------------------
    def get_node_info(self) -> dict:
        """`get system status`を実行し、`self.msw_info`に反映する。"""
        let = self.get.system_status.get()
        if let['code'] != 0:
            return let

        status = self.get.system_status
        self.msw_info.hostname = status.hostname
        self.msw_info.serial = status.serial
        self.msw_info.model = status.model
        self.msw_info.major = status.major
        self.msw_info.minor = status.minor
        self.msw_info.patch = status.patch
        self.msw_info.build = status.build
        self.msw_info.version = status.version

        return let
