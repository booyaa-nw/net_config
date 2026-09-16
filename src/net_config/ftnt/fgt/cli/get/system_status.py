"""`get system status`の実行・パース。

抽出ロジックは旧実装(`fg/cli`・`fgt/cli`・`過去/forti_config_backup/cli/base.py`の
`get_node_info()`/`FortiCli.get_node_info()`)の正規表現をそのまま踏襲している。
実機での再検証はまだ行っていない(このチャットでは実機に接続できないため)。
"""
from __future__ import annotations

import re

VERSION_RE = re.compile(
    r'Version:\s*(?P<model>\S+)\s+v(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+),build(?P<build>\d+)'
)
SERIAL_RE = re.compile(r'Serial-Number:\s*(?P<serial>\S+)')
HOSTNAME_RE = re.compile(r'Hostname:\s*(?P<hostname>\S+)')
MANAGE_VDOM_RE = re.compile(r'Current virtual domain:\s*(?P<vdom>\S+)')
VDOM_MODE_RE = re.compile(r'Virtual domain configuration:\s*(?P<mode>\S+)')
HA_MODE_RE = re.compile(r'Current HA mode:\s*(?P<mode>[^\s,]+)(?:,\s*(?P<role>\S+))?')


class SystemStatus:
    """`cli.get.system_status`名前空間。"""

    def __init__(self, cli):
        self.cli = cli

        self.hostname = ''
        self.serial = ''
        self.model = ''
        self.major = ''
        self.minor = ''
        self.patch = ''
        self.build = ''
        self.version = ''
        self.manage_vdom = 'root'
        self.vdom_mode = 'no-vdom'
        self.ha_mode = ''
        self.ha_role = ''
        self.raw_output = ''

    def get(self, timeout: float = None) -> dict:
        """`get system status`を実行し、結果を自身の属性にパースして格納する。

        戻り値は{'code', 'msg', 'output'}(生の実行結果)。パース結果は
        `self.hostname`等のインスタンス属性から参照する。
        """
        let = self.cli.execute_command_no_page('get system status', timeout=timeout)
        if let['code'] != 0:
            return let

        output = let['output']
        self.raw_output = output
        self._parse(output)

        return let

    def _parse(self, output: str) -> None:
        m = VERSION_RE.search(output)
        if m:
            self.model = m.group('model')
            self.major = m.group('major')
            self.minor = m.group('minor')
            self.patch = m.group('patch')
            self.build = m.group('build')
            self.version = f'{self.major}.{self.minor}.{self.patch}'

        m = SERIAL_RE.search(output)
        if m:
            self.serial = m.group('serial')

        m = HOSTNAME_RE.search(output)
        if m:
            self.hostname = m.group('hostname')

        m = MANAGE_VDOM_RE.search(output)
        if m:
            self.manage_vdom = m.group('vdom')

        m = VDOM_MODE_RE.search(output)
        if m:
            mode = m.group('mode').lower()
            if mode == 'disable':
                self.vdom_mode = 'no-vdom'
            elif mode == 'multiple':
                self.vdom_mode = 'multi-vdom'

        m = HA_MODE_RE.search(output)
        if m:
            raw_mode = m.group('mode')
            if raw_mode == 'a-a':
                self.ha_mode = 'active-active'
            elif raw_mode == 'a-p':
                self.ha_mode = 'active-passive'
            else:
                self.ha_mode = 'standalone'
            self.ha_role = m.group('role') or ''
