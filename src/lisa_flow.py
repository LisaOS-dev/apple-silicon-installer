# SPDX-License-Identifier: MIT
"""The install and the undo, one journalled step at a time
(docs /system/install, M1 Macs). `mac` does the acts; this decides them.

A stop is never finished halfway: what a stopped install had created is
removed by the record and made again, so an install that ends is one that
ran from its first partition to its last without a break.
"""
from lisa_preflight import Refused
from lisa_record import Unexplained, grow_limit, only_these_changed, undo_plan


class Flow:
    def __init__(self, mac, record, say=lambda text: None):
        self.mac, self.record, self.say = mac, record, say

    def install(self, install, plan):
        self.record.begin(install, self.mac.disk(), self.mac.table(), plan["container"])

    def resume(self):
        pass

    def undo(self):
        pass
