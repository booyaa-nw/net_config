"""`execute backup all-settings ftp ...`(FortiAnalyzerのシステム全体バックアップ)の実行。

## コマンド書式(ユーザー指定)

```
execute backup all-settings ftp <ftp_server_address> <filename> <ftp_user> <ftp_password> <config_password>
```

`<ftp_server_address>`は、FTPサーバが標準ポート(21番)以外でlistenしている場合、
`<IPアドレス>:<ポート番号>`という形式で指定する(ユーザー指定)。

実機サンプル(ユーザー提供):

```
FAZ_VM # execute backup all-settings ftp 172.31.100.173 faz_vm_system_backup.dat nwadmin P@ssw0rd P@ssw0rd
Starting backup all settings in background, Please wait.

FAZ_VM # MD5: bd5be0cc198eeff968a8d2f3311061de
Starting transfer the backup file to FTP server...
Transferred 214.381M of 214.381M in 0:00:18s (11.709M/s)
Backup all settings...Ok.

FAZ_VM #
```

## 非同期実行についての注意点(ユーザー指定)

他のコマンドと異なり、このコマンドはFAZ側で**バックグラウンド実行**される。

1. コマンド入力後、`Starting backup all settings in background, Please wait.`という
   メッセージが表示された直後にプロンプトが返ってくる(ここまでは通常のコマンドと
   同じで、scrapliの`send_command()`が素直に完了を検出できる)。
2. その後、非同期に`MD5: ...` / `Starting transfer the backup file to FTP server...` /
   `Transferred ... in ...` / `Backup all settings...Ok.`(または`...Failed.`)という
   出力が**プロンプト無しで**続けて表示される。バックアップの成否はこの最後の行
   (`Backup all settings...`で始まる行)でしか判定できない。
3. `Backup all settings...Ok.`/`...Failed.`が表示された後は**プロンプトが表示されない**。
   そのため、この文字列を確認した時点で一度Enter(空コマンド)を送ってやる必要がある。
4. バージョンによって成功時の表記("Ok."かどうか)に揺れがあり得るため、
   ユーザーの助言により「`Ok`(大文字小文字を区別しない)で始まらなければ失敗」と
   判定する。

## 実装方針: 完了判定パターンの一時差し替え

上記1〜2を1回の`execute_command()`呼び出しでまとめて待ち受けるため、
`net_config.ftnt.fgt.cli.execute.tac_report`と同じ手法(`comms_prompt_pattern`を
実行中だけ一時的に差し替える)を使う。差し替え先のパターンは、"Backup all
settings..."で始まる行そのものを完了の合図とみなす(`^.*Backup all settings\\.\\.\\..*$`、
`re.M`下で行頭からではなく行のどこかにこの文字列を含む行、という緩い条件で十分
判別できる: バックアップ処理中の他の出力(MD5・転送進捗)にこの文字列が偶然
含まれることは考えにくいため、`execute tac report`のホスト名限定・行頭アンカーほど
厳格にする必要はないと判断した)。

これにより、`execute_command()`は「`Starting backup all settings...`」の表示だけでなく、
非同期の転送・完了メッセージまで**丸ごと1回の呼び出しで待ち受けて回収する**
(scrapliの`_read_until_prompt()`が、指定したパターンにマッチするまでバッファを
読み続ける、という挙動をそのまま利用している)。

完了判定後は、コマンド完了時と同じく`comms_prompt_pattern`を元に戻し、
(上記3の通り)プロンプトが出ていない状態を復帰させるため、空コマンド
(空文字列、Enterのみ相当)を送って通常のプロンプト待受に戻す。

## `strip_prompt=False`が必須な理由(2026-09-23、実機で発見した不具合の修正)

scrapliの`send_command()`は既定で`strip_prompt=True`であり、内部の
`_process_output()`は読み込んだバッファに対して`comms_prompt_pattern`
(その時点で有効な、つまり上記の通り一時差し替え済みのパターン)を
`re.sub(..., repl=b"")`で**丸ごと削除**する(`re.M`付きなので、パターンに
マッチする行そのものが消える)。

本モジュールは"Backup all settings...Ok."という**出力内容そのもの**を一時的な
`comms_prompt_pattern`として使っているため、`strip_prompt=True`のままだと、
読み込み終了の合図として使ったまさにその行が、`_COMPLETION_WORD_RE`で
探そうとしている行ごとscrapliに削除されてしまう。実機テストで
「`completion message ('Backup all settings...') was not found in output`」という
エラーになる不具合として発覚した(FTP転送自体は正常に完了していたにも
関わらず`System: NG`と誤判定されていた)。`execute tac report`
(`net_config.ftnt.fgt.cli.execute.tac_report`)の一時差し替えパターンは
実機の**プロンプト行**(`^<hostname> # $`のような形)そのものなので、除去されても
レポート本文には影響しない、という違いがある(あちらは同じ問題を踏まない)。

対策として、本モジュールの`execute_command()`呼び出しでは`strip_prompt=False`を
明示的に指定し、完了行を含む出力全体を保持したまま`_COMPLETION_WORD_RE`で
検索できるようにしている。

`detect_errors=False`を指定し、`FgtCli`/`FazCli`共通の汎用エラーキーワード検出
(`ERROR_PATTERNS`)には頼らない。判定は本モジュール自身が「Backup all settings...」の
直後の単語が"Ok"で始まるかどうかで行う(ユーザー指定の判定方針をそのまま実装)。
"""
from __future__ import annotations

import re
from typing import Optional

# システムバックアップは全設定+ライセンス等を含み、環境によっては数百MB〜規模に
# なることがある(ユーザー提供の実機サンプルでは214MBの転送に約18秒)。転送速度や
# 環境差を考慮し、他コマンドよりかなり長いデフォルトタイムアウトを設定する。
DEFAULT_TIMEOUT = 1800.0

# "Starting backup all settings..."の表示後、非同期に続く出力の完了を検知するための
# 一時的なcomms_prompt_pattern。`execute tac report`(net_config.ftnt.fgt.cli.execute.tac_report)
# ほど厳格なアンカー(ホスト名限定・行頭のみ)にしていないのは、"Backup all settings..."
# という文字列自体がバックアップ処理特有の固定文言であり、MD5/転送進捗等の他の出力行に
# 偶然出現するとは考えにくいため(tac reportのように大量の自由形式テキストを含む
# レポートではない)。
_BACKUP_COMPLETE_PATTERN = r'^.*Backup all settings\.\.\..*$'

_COMPLETION_WORD_RE = re.compile(r'Backup all settings\.\.\.\s*(\S+)')


class BackupAllSettings:
    def __init__(self, cli):
        self.cli = cli

    def run(self, ftp_addr: str, filename: str, ftp_user: str, ftp_password: str,
            config_password: str, ftp_port: Optional[int] = None,
            timeout: Optional[float] = None) -> dict:
        """`execute backup all-settings ftp ...`を実行し、完了(成功/失敗)まで待つ。

        Args:
            ftp_addr: バックアップ先FTPサーバのIPアドレス(こちらからFAZへ到達可能な、
                受信側=このツールを動かしているホストのアドレス)。
            filename: FTPサーバ上に保存させるファイル名。
            ftp_user / ftp_password: FTPサーバへのログイン情報。
            config_password: バックアップファイルの暗号化パスワード(FTPのログイン
                パスワードとは別。旧実装(FGT系ツール)には無い、FAZ固有の引数)。
            ftp_port: FTPサーバのポート番号。`None`または21の場合はアドレスに
                ポートを付与しない(標準ポート)。それ以外の場合は
                `<ftp_addr>:<ftp_port>`という形式でコマンドに渡す(ユーザー指定)。
            timeout: コマンド全体(非同期の転送完了まで含む)のタイムアウト(秒)。
                未指定時は`DEFAULT_TIMEOUT`(1800秒)。

        Returns:
            {'code', 'msg', 'output'}。`code == 0`は"Backup all settings...Ok."
            (大文字小文字を区別せず"Ok"で始まる)を確認できたことを意味する。
            ログイン未済・コマンド送信自体の失敗・タイムアウト・"Ok"以外の完了語
            (例: "Failed.")のいずれの場合も`code == 1`を返す。
        """
        if self.cli.conn is None:
            return {'code': 1, 'msg': '[Error] Not logged in', 'output': ''}

        addr_arg = ftp_addr if not ftp_port or ftp_port == 21 else f'{ftp_addr}:{ftp_port}'
        cmd = (
            f'execute backup all-settings ftp {addr_arg} {filename} '
            f'{ftp_user} {ftp_password} {config_password}'
        )

        original_pattern = self.cli.conn.comms_prompt_pattern
        self.cli.conn.comms_prompt_pattern = _BACKUP_COMPLETE_PATTERN
        try:
            # strip_prompt=False必須(モジュールdocstring「`strip_prompt=False`が
            # 必須な理由」参照): 完了判定に使う行そのものをscrapliに削除されないため。
            let = self.cli.execute_command(cmd, timeout=timeout or DEFAULT_TIMEOUT,
                                            detect_errors=False, strip_prompt=False)
        finally:
            self.cli.conn.comms_prompt_pattern = original_pattern

        if let['code'] != 0:
            # 接続断・タイムアウト等、コマンド送信自体が失敗したケース。
            return let

        # "Backup all settings...Ok."の後はプロンプトが表示されないままになっているため、
        # 空コマンド(Enterのみ相当)を送って通常のプロンプト待受状態に復帰させる
        # (ユーザー指定の注意点)。この呼び出し自体の成否は`run()`全体の結果には
        # 影響させない(復帰に失敗しても、バックアップ自体の成否判定は既に得られた
        # 出力から行えるため)。
        self.cli.execute_command('', timeout=5.0, detect_errors=False)

        output = let['output']
        m = _COMPLETION_WORD_RE.search(output)
        if not m:
            return {
                'code': 1,
                'msg': "[Error] execute backup all-settings: completion message "
                       "('Backup all settings...') was not found in output",
                'output': output,
            }

        completion_word = m.group(1)
        if not completion_word.lower().startswith('ok'):
            return {
                'code': 1,
                'msg': f"[Error] execute backup all-settings: completion word was "
                       f"{completion_word!r}, expected something starting with 'Ok'",
                'output': output,
            }

        return {'code': 0, 'msg': '', 'output': output}
