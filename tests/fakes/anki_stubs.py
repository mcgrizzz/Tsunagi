import sys
import types


class _TaskMan:
    def run_on_main(self, fn):
        fn()


class _FakeMainWindow:
    def __init__(self):
        self.col = None
        self.taskman = _TaskMan()
        self.pm = types.SimpleNamespace(name="User 1")
        self.progress = types.SimpleNamespace(start=lambda *a, **k: None, finish=lambda: None)

    def requireReset(self, *args, **kwargs):
        pass

    def reset(self, *args, **kwargs):
        pass


mw = _FakeMainWindow()


class QueryOp:
    def __init__(self, *, parent, op, success):
        self._op = op
        self._success = success
        self._failure = None

    def failure(self, cb):
        self._failure = cb

    def run_in_background(self):
        try:
            res = self._op(mw.col)
        except Exception as e:
            if self._failure is None:
                raise
            self._failure(e)
        else:
            self._success(res)


class CollectionOp:
    def __init__(self, *, parent, op):
        self._op = op
        self._success = None
        self._failure = None

    def success(self, cb):
        self._success = cb

    def failure(self, cb):
        self._failure = cb

    def run_in_background(self, *, initiator=None):
        self.initiator = initiator
        try:
            res = self._op(mw.col)
        except Exception as e:
            if self._failure is None:
                raise
            self._failure(e)
        else:
            self.result = res
            if self._success is not None:
                self._success(res)


def install() -> None:
    if "aqt" in sys.modules:
        return

    aqt_mod = types.ModuleType("aqt")
    aqt_mod.mw = mw
    aqt_ops_mod = types.ModuleType("aqt.operations")
    aqt_ops_mod.QueryOp = QueryOp
    aqt_ops_mod.CollectionOp = CollectionOp
    aqt_mod.operations = aqt_ops_mod

    sys.modules["aqt"] = aqt_mod
    sys.modules["aqt.operations"] = aqt_ops_mod
