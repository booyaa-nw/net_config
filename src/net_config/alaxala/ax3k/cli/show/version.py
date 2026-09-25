"""`show version`のパース(モデル・ソフトウェア種別・バージョン)。

実機出力例(AX3660S、ユーザー提供のtech-supportサンプルより):

```
Date 2026/09/23 14:18:55 JST
Model: AX3660S-48T4XW
S/W: OS-L3M Ver. 12.1.W
H/W: Main board
```
"""
from __future__ import annotations

import re

MODEL_RE = re.compile(r'^\s*Model:\s*(\S+)', re.M)
SW_RE = re.compile(r'^\s*S/W:\s*(\S+)\s+Ver\.\s*(\S+)', re.M)


class Version:
    def __init__(self, cli):
        self.cli = cli
        self.model = ''
        self.software = ''
        self.version = ''

    def get(self, timeout: float = None) -> dict:
        let = self.cli.execute_command('show version', timeout=timeout)
        if let['code'] != 0:
            return let
        self.parse(let['output'])
        if not self.version:
            let['code'] = 1
            let['msg'] = '[Error] show version: failed to parse software version'
        return let

    def parse(self, output: str) -> None:
        m = MODEL_RE.search(output)
        self.model = m.group(1) if m else ''
        m = SW_RE.search(output)
        if m:
            self.software, self.version = m.group(1), m.group(2)
        else:
            self.software, self.version = '', ''
