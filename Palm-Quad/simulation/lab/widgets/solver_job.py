"""One subprocess at a time per page. Only fixed local scripts, no shell."""
import json
from PySide6.QtCore import QObject, QProcess, QTimer


class SolverJob(QObject):
    def __init__(self, owner, failed):
        super().__init__(owner)
        self.failed = failed
        self.proc = None

    def run(self, program, args, data, done, timeout=60000, env=None):
        self.stop()
        proc = self.proc = QProcess(self)
        if env is not None:
            proc.setProcessEnvironment(env)
        timer = QTimer(proc)
        timer.setSingleShot(True)

        def finish(ok, reason=""):
            if self.proc is not proc:
                return
            self.proc = None
            timer.stop()
            if proc.state() != QProcess.NotRunning:
                proc.kill()
            proc.deleteLater()
            try:
                if not ok:
                    msg = bytes(proc.readAllStandardError()).decode("utf8","replace")
                    raise ValueError(reason + " " + msg[-300:])
                result = json.loads(bytes(proc.readAllStandardOutput()).strip().splitlines()[-1])
                done(result)
            except Exception as exc:
                self.failed(str(exc))

        timer.timeout.connect(lambda: finish(False, "超时，已终止"))
        proc.finished.connect(lambda code, status: finish(code == 0 and status == QProcess.NormalExit, "外部计算失败"))
        proc.errorOccurred.connect(lambda err: finish(False, str(err)))
        proc.start(str(program), list(map(str,args)))
        proc.write(data)
        proc.closeWriteChannel()
        timer.start(timeout)

    def stop(self):
        proc, self.proc = self.proc, None
        if proc:
            proc.kill()
            proc.waitForFinished(1000)
            proc.deleteLater()
