"""Alaxala AX3000シリーズ1台分の情報を保持するデータクラス。

`net_config.ftnt.faz.model.faz_info.FazInfo`と同様の構成。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class AxInfo:
    # コンフィグ上のホスト名(`hostname "..."`)。ファイル名に使う。
    hostname: str = ''
    # CLIプロンプトに表示されている装置名(`ax3660s-01>`の`ax3660s-01`部分)。
    # 完了判定用のプロンプトパターン生成に使う(コンフィグ上のホスト名と
    # 常に一致するとは限らないため、hostnameとは別に保持する)。
    prompt_name: str = ''
    addr: str = ''
    user: str = ''
    password: str = ''
    # 装置管理者モード(enable)のパスワード。空の場合はログインパスワードを使う
    # (enableパスワード未設定の装置ではそもそも入力を求められないため無害)。
    enable_password: str = ''
    alias: str = ''
    ssh_port: int = 22

    # `show version`から取得("S/W: OS-L3M Ver. 12.1.W"の"12.1.W"部分)。
    version: str = ''
    software: str = ''
    model: str = ''

    enabled: bool = False
    node_info_flg: bool = False
